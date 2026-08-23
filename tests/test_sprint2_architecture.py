import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sportsmodel.leagues import get_league, list_leagues
from sportsmodel.migrations import MIGRATIONS, apply_migrations, current_schema_version

# Regression note: this test used to call the legacy root-level
# prediction_ledger.init_prediction_ledger() in setUp before running
# apply_migrations(). That module creates its own OLD-shape `predictions`
# table, which silently wins over migration 2's CREATE TABLE IF NOT EXISTS
# and made this test fail with "no such column: prediction_time" -- a test
# fixture bug, not a bug in the canonical migrations themselves (verified:
# apply_migrations succeeds cleanly against a genuinely fresh db). See
# docs/ledger_consolidation_plan.md for the full legacy-vs-canonical writeup
# and tests/test_ledger_conflict_regression.py for a dedicated repro of that
# incompatibility. This test now exercises apply_migrations() on its own,
# which is what it always meant to test.
ALL_MIGRATION_VERSIONS = [version for version, _name, _sql in MIGRATIONS]


class Sprint2ArchitectureTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp_dir.name) / "sportsmodel.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_migrations_are_additive_and_idempotent(self):
        self.assertEqual(apply_migrations(self.db), ALL_MIGRATION_VERSIONS)
        self.assertEqual(apply_migrations(self.db), [])
        self.assertEqual(current_schema_version(self.db), max(ALL_MIGRATION_VERSIONS))
        with closing(sqlite3.connect(self.db)) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            league_count = conn.execute("SELECT COUNT(*) FROM leagues").fetchone()[0]
        self.assertTrue(
            {
                "events",
                "predictions",
                "leagues",
                "teams",
                "provider_events",
                "data_ingestion_runs",
                "schema_migrations",
            }.issubset(tables)
        )
        self.assertGreaterEqual(league_count, 7)

    def test_league_registry_maps_both_providers(self):
        mlb = get_league("mlb")
        self.assertEqual(mlb.odds_api_key, "baseball_mlb")
        self.assertEqual(mlb.sportsdataio_code, "MLB")
        self.assertGreaterEqual(len(list_leagues()), 7)

    def test_unknown_league_is_rejected(self):
        with self.assertRaises(ValueError):
            get_league("not-a-league")


if __name__ == "__main__":
    unittest.main()
