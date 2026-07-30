import sqlite3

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


def test_repeat_scan_does_not_duplicate_prediction(tmp_path):
    db = str(tmp_path / "ledger.db")
    init_prediction_ledger(db)
    assert record_predictions(db, [_row()]) == (1, 0)
    assert record_predictions(db, [_row()]) == (0, 1)
    with sqlite3.connect(db) as conn:
        count, observations = conn.execute(
            "SELECT COUNT(*), MAX(observation_count) FROM predictions"
        ).fetchone()
    assert count == 1
    assert observations == 2


def test_settlement_is_idempotent(tmp_path):
    db = str(tmp_path / "ledger.db")
    record_predictions(db, [_row()])
    assert settle_completed_event(db, "event-1", 5, 3) == 1
    assert settle_completed_event(db, "event-1", 5, 3) == 0
    with sqlite3.connect(db) as conn:
        result, pnl = conn.execute(
            "SELECT result, pnl_units FROM settlements"
        ).fetchone()
    assert result == "WIN"
    assert round(pnl, 2) == 0.80


def test_grades_spreads_totals_and_pushes():
    assert grade_prediction("spreads", "Away", 1.5, "Home", "Away", 4, 3) == "WIN"
    assert grade_prediction("spreads", "Away", 1.0, "Home", "Away", 4, 3) == "PUSH"
    assert grade_prediction("totals", "Over", 6.5, "Home", "Away", 4, 3) == "WIN"
    assert grade_prediction("totals", "Under", 7.0, "Home", "Away", 4, 3) == "PUSH"
