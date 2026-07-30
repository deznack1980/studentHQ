import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path

from prediction_ledger import (
    grade_prediction,
    init_prediction_ledger,
    record_predictions,
    settle_completed_event,
)


def _row():
    return {
        "event_id": "event-1",
        "provider_event_id": "provider-1",
        "snapshot_id": "snapshot-1",
        "snapshot_time": "2026-07-30T12:00:00+00:00",
        "sport": "baseball_mlb",
        "commence_time": "2026-07-30T23:00:00Z",
        "home_team": "Home",
        "away_team": "Away",
        "market": "h2h",
        "selection": "Home",
        "point": None,
        "odds": -125,
        "bookmaker": "Example",
        "model_probability": 0.57,
        "market_probability": 0.54,
        "edge_pct": 3.0,
        "signal_tier": "WATCH",
    }


class PredictionLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp_dir.name) / "ledger.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_repeat_scan_does_not_duplicate_prediction(self):
        init_prediction_ledger(self.db)
        self.assertEqual(record_predictions(self.db, [_row()]), (1, 0))
        self.assertEqual(record_predictions(self.db, [_row()]), (0, 1))
        with closing(sqlite3.connect(self.db)) as conn, conn:
            count, observations = conn.execute(
                "SELECT COUNT(*), MAX(observation_count) FROM predictions"
            ).fetchone()
        self.assertEqual(count, 1)
        self.assertEqual(observations, 2)

    def test_settlement_is_idempotent(self):
        record_predictions(self.db, [_row()])
        self.assertEqual(settle_completed_event(self.db, "event-1", 5, 3), 1)
        self.assertEqual(settle_completed_event(self.db, "event-1", 5, 3), 0)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            result, pnl = conn.execute(
                "SELECT result, pnl_units FROM settlements"
            ).fetchone()
        self.assertEqual(result, "WIN")
        self.assertEqual(round(pnl, 2), 0.80)

    def test_grades_spreads_totals_and_pushes(self):
        self.assertEqual(
            grade_prediction("spreads", "Away", 1.5, "Home", "Away", 4, 3),
            "WIN",
        )
        self.assertEqual(
            grade_prediction("spreads", "Away", 1.0, "Home", "Away", 4, 3),
            "PUSH",
        )
        self.assertEqual(
            grade_prediction("totals", "Over", 6.5, "Home", "Away", 4, 3),
            "WIN",
        )
        self.assertEqual(
            grade_prediction("totals", "Under", 7.0, "Home", "Away", 4, 3),
            "PUSH",
        )


if __name__ == "__main__":
    unittest.main()
