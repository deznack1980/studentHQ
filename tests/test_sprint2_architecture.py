import sqlite3
import tempfile
import unittest
from pathlib import Path

from prediction_ledger import init_prediction_ledger
from sportsmodel.leagues import get_league, list_leagues
from sportsmodel.migrations import apply_migrations, current_schema_version


class Sprint2ArchitectureTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp_dir.name) / "sportsmodel.db")
        init_prediction_ledger(self.db)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_migrations_are_additive_and_idempotent(self):
        self.assertEqual(apply_migrations(self.db), [1])
        self.assertEqual(apply_migrations(self.db), [])
        self.assertEqual(current_schema_version(self.db), 1)
        with sqlite3.connect(self.db) as conn:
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
