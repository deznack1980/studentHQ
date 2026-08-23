import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from hq_sync import build_hq_payload
from sportsmodel.migrations import apply_migrations
from sportsmodel.prediction_ledger import Prediction, record_prediction

# Regression note: this test used to hand-build OLD-shape `events`/`predictions`
# tables (matching the legacy root-level prediction_ledger schema) and assert
# payload["source"] == "sportsmodel-sqlite-ledger". hq_sync.build_hq_payload
# was updated to read the canonical migrated schema and now returns
# "sportsmodel-canonical-ledger" -- the fixture was never updated to match,
# so it failed with "no such column: league_id" (a stale-test bug, not a bug
# in hq_sync.py or the canonical migrations -- see
# docs/ledger_consolidation_plan.md). This now builds the real canonical
# schema via apply_migrations() and writes through the real canonical
# record_prediction(), so it exercises the actual current behavior.


class HqSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self.temp_dir.name) / "sportsmodel.db")
        apply_migrations(self.db_file)
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            conn.execute(
                """
                CREATE TABLE scans (
                    scan_id TEXT PRIMARY KEY, run_time TEXT NOT NULL, sports_scanned TEXT,
                    total_games INTEGER, total_best_line_rows INTEGER, total_signal_rows INTEGER
                )
                """
            )
            conn.execute(
                "INSERT INTO scans VALUES ('scan-1', '2026-08-02T20:45:00Z', 'baseball_mlb', 56, 168, 10)"
            )
        record_prediction(
            self.db_file,
            Prediction(
                league_id="MLB", event_id="event-1", market="h2h", selection="Arizona Diamondbacks",
                model_probability=0.574, model_name="market-consensus", model_version="market-consensus-v2",
                prediction_time="2026-08-02T20:45:00Z", commence_time="2026-08-03T02:10:00Z",
                home_team="Arizona Diamondbacks", away_team="San Diego Padres",
                market_probability=0.541, edge_pct=3.3, offered_odds=-118, bookmaker="Example",
                recommendation="BET",
            ),
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_builds_canonical_hq_payload(self):
        payload = build_hq_payload(self.db_file)
        self.assertEqual(payload["source"], "sportsmodel-canonical-ledger")
        self.assertEqual(len(payload["picks"]), 1)
        self.assertEqual(payload["picks"][0]["league"], "MLB")
        self.assertEqual(payload["picks"][0]["entryOdds"], -118)
        self.assertEqual(payload["providerStatus"][0]["status"], "LIVE")
        self.assertNotIn("token", payload)


if __name__ == "__main__":
    unittest.main()
