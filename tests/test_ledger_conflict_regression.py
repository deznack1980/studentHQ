"""Regression tests for the legacy-vs-canonical prediction_ledger conflict
documented in docs/ledger_consolidation_plan.md.

Part 1 reproduces the conflict itself (locked in as a regression test so
nobody accidentally reintroduces a call to the legacy ledger against a
canonical-schema db without noticing). Part 2 verifies generate_daily_report.py
now uses the canonical ledger successfully and doesn't create the legacy
orphan tables.
"""
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _row():
    return {
        "event_id": "repro-event-1", "provider_event_id": "repro-1", "snapshot_id": "s1",
        "snapshot_time": "2026-08-22T00:00:00+00:00", "sport": "baseball_mlb",
        "commence_time": "2026-08-22T23:00:00Z", "home_team": "Home", "away_team": "Away",
        "market": "h2h", "selection": "Home", "point": None, "odds": -120,
        "bookmaker": "Example", "model_probability": 0.55, "market_probability": 0.52,
        "edge_pct": 3.0, "signal_tier": "WATCH",
    }


class LegacyLedgerConflictReproTests(unittest.TestCase):
    """Part 1: the legacy module really is incompatible with the canonical schema."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = self.tmp / "sports_intelligence.db"
        sys.path.insert(0, str(REPO_ROOT))
        from sportsmodel_runtime import ensure_sportsmodel_package
        ensure_sportsmodel_package()
        from sportsmodel.migrations import apply_migrations
        apply_migrations(str(self.db))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_legacy_record_predictions_raises_against_canonical_schema(self):
        """As of migration 5 (which adds the canonical `events` table -- see
        docs/ledger_consolidation_plan.md), the legacy module's incompatible
        `CREATE TABLE IF NOT EXISTS events` is now itself a no-op against the
        canonical shape, so the INSERT fails one column earlier (events.sport
        instead of predictions.model_version_id) than it used to. The
        assertion checks for "no such column" generically rather than pinning
        the exact column, since the point is the schema conflict itself, not
        which column happens to be hit first.
        """
        from prediction_ledger import record_predictions

        before = self._tables()
        with self.assertRaises(sqlite3.OperationalError) as ctx:
            record_predictions(str(self.db), [_row()])
        self.assertIn("no such column", str(ctx.exception))

        after = self._tables()
        new_tables = after - before
        self.assertEqual(
            new_tables, {"model_versions", "results", "settlements"},
            "legacy init_prediction_ledger() still creates orphan tables before the incompatible "
            "INSERT fails -- 'events' is no longer one of them because migration 5 already created "
            "the canonical version of that table",
        )

    def _tables(self) -> set[str]:
        with closing(sqlite3.connect(self.db)) as conn:
            return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


class GenerateDailyReportUsesCanonicalLedgerTests(unittest.TestCase):
    """Part 2: after the fix, generate_daily_report.py's ledger write succeeds
    against the canonical schema and creates no legacy tables."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db_path = self.tmp / "sports_intelligence.db"
        sys.path.insert(0, str(REPO_ROOT))
        from sportsmodel_runtime import ensure_sportsmodel_package
        ensure_sportsmodel_package()
        from sportsmodel.migrations import apply_migrations
        apply_migrations(str(self.db_path))
        self._seed_live_game()
        # build_team_stats() reads this unconditionally; header-only is enough.
        (self.tmp / "mlb_features.csv").write_text(
            "home_team,away_team,home_moneyline,away_moneyline,home_score,away_score,home_win,away_win\n",
            encoding="utf-8",
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_live_game(self):
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS scans (
                    scan_id TEXT PRIMARY KEY, run_time TEXT NOT NULL, sports_scanned TEXT,
                    total_games INTEGER, total_best_line_rows INTEGER, total_signal_rows INTEGER
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS line_snapshots (
                    id TEXT PRIMARY KEY, scan_id TEXT NOT NULL, snapshot_time TEXT NOT NULL,
                    sport TEXT NOT NULL, event_id TEXT NOT NULL, commence_time TEXT,
                    home_team TEXT, away_team TEXT, market TEXT, outcome_name TEXT, point REAL,
                    bookmaker TEXT, odds INTEGER, implied_prob REAL, consensus_prob REAL,
                    edge_pct REAL, signal_tier TEXT, prev_odds INTEGER, open_odds INTEGER,
                    move_from_prev INTEGER, move_from_open INTEGER
                )"""
            )
            conn.execute(
                "INSERT INTO scans VALUES ('scan-1', '2026-08-22T10:00:00Z', 'baseball_mlb', 1, 2, 0)"
            )
            conn.execute(
                """INSERT INTO line_snapshots VALUES (
                    'snap-home', 'scan-1', '2026-08-22T10:00:00Z', 'baseball_mlb', 'evt-1',
                    '2026-08-22T23:00:00Z', 'New York Yankees', 'Boston Red Sox', 'h2h',
                    'New York Yankees', NULL, 'best', -150, 0.6, 0.55, 5.0, 'WATCH',
                    NULL, NULL, NULL, NULL
                )"""
            )
            conn.execute(
                """INSERT INTO line_snapshots VALUES (
                    'snap-away', 'scan-1', '2026-08-22T10:00:00Z', 'baseball_mlb', 'evt-1',
                    '2026-08-22T23:00:00Z', 'New York Yankees', 'Boston Red Sox', 'h2h',
                    'Boston Red Sox', NULL, 'best', 130, 0.4, 0.45, -5.0, 'TRACK',
                    NULL, NULL, NULL, NULL
                )"""
            )

    def test_ledger_write_succeeds_and_creates_no_legacy_tables(self):
        before = self._tables()
        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "generate_daily_report.py")],
            cwd=str(self.tmp), capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

        after = self._tables()
        self.assertEqual(after - before, set(), "no legacy tables should be created")

        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM predictions WHERE league_id = 'MLB'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["data_mode"], "live_paper")
        self.assertEqual(rows[0]["source_type"], "model")
        self.assertEqual(rows[0]["model_name"], "mlb-edge-model")

    def _tables(self) -> set[str]:
        with closing(sqlite3.connect(self.db_path)) as conn:
            return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


if __name__ == "__main__":
    unittest.main()
