import sqlite3
import tempfile
import unittest
from pathlib import Path

from hq_sync import build_hq_payload


class HqSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self.temp_dir.name) / "sportsmodel.db")
        with sqlite3.connect(self.db_file) as conn:
            conn.executescript(
                """
                CREATE TABLE events (
                    event_id TEXT PRIMARY KEY, sport TEXT, commence_time TEXT,
                    home_team TEXT, away_team TEXT
                );
                CREATE TABLE predictions (
                    prediction_id TEXT PRIMARY KEY, event_id TEXT, market TEXT,
                    selection TEXT, point REAL, entry_odds INTEGER,
                    entry_bookmaker TEXT, model_probability REAL,
                    market_probability REAL, edge_pct REAL, signal_tier TEXT,
                    first_seen_at TEXT, last_seen_at TEXT, observation_count INTEGER
                );
                CREATE TABLE settlements (
                    prediction_id TEXT PRIMARY KEY, result TEXT, pnl_units REAL,
                    settled_at TEXT
                );
                CREATE TABLE scans (
                    run_time TEXT, total_games INTEGER, total_best_line_rows INTEGER,
                    total_signal_rows INTEGER
                );
                CREATE TABLE data_ingestion_runs (
                    provider TEXT, completed_at TEXT, status TEXT,
                    rows_received INTEGER, started_at TEXT
                );
                INSERT INTO events VALUES (
                    'event-1', 'baseball_mlb', '2026-08-03T02:10:00Z',
                    'Arizona Diamondbacks', 'San Diego Padres'
                );
                INSERT INTO predictions VALUES (
                    'pick-1', 'event-1', 'h2h', 'Arizona Diamondbacks', NULL,
                    -118, 'Example', 0.574, 0.541, 3.3, 'BET',
                    '2026-08-02T20:40:00Z', '2026-08-02T20:45:00Z', 2
                );
                INSERT INTO scans VALUES ('2026-08-02T20:45:00Z', 56, 168, 10);
                """
            )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_builds_canonical_hq_payload(self):
        payload = build_hq_payload(self.db_file)
        self.assertEqual(payload["source"], "sportsmodel-sqlite-ledger")
        self.assertEqual(len(payload["picks"]), 1)
        self.assertEqual(payload["picks"][0]["league"], "MLB")
        self.assertEqual(payload["picks"][0]["entryOdds"], -118)
        self.assertEqual(payload["providerStatus"][0]["status"], "LIVE")
        self.assertNotIn("token", payload)


if __name__ == "__main__":
    unittest.main()
