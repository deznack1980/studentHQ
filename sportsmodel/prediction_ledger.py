from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Prediction:
    league_id: str
    event_id: str
    market: str
    selection: str
    model_probability: float
    model_name: str
    model_version: str
    prediction_time: str
    commence_time: str | None = None
    home_team: str | None = None
    away_team: str | None = None
    point: float | None = None
    market_probability: float | None = None
    edge_pct: float | None = None
    offered_odds: int | None = None
    bookmaker: str | None = None
    feature_version: str | None = None
    confidence_score: float | None = None
    recommendation: str = "TRACK"
    stake_units: float = 0.0
    rationale: str | None = None


def record_prediction(db_file: str, prediction: Prediction) -> str:
    """Append a prediction to the permanent ledger; returns prediction_id."""
    prediction_id = str(uuid.uuid4())
    row = {
        "prediction_id": prediction_id,
        "created_at": _utc_now(),
        **prediction.__dict__,
    }
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            """
            INSERT INTO predictions (
                prediction_id, created_at, prediction_time, league_id, event_id,
                commence_time, home_team, away_team, market, selection, point,
                model_probability, market_probability, edge_pct, offered_odds,
                bookmaker, model_name, model_version, feature_version,
                confidence_score, recommendation, stake_units, rationale
            ) VALUES (
                :prediction_id, :created_at, :prediction_time, :league_id, :event_id,
                :commence_time, :home_team, :away_team, :market, :selection, :point,
                :model_probability, :market_probability, :edge_pct, :offered_odds,
                :bookmaker, :model_name, :model_version, :feature_version,
                :confidence_score, :recommendation, :stake_units, :rationale
            )
            """,
            row,
        )
        conn.execute(
            "INSERT INTO prediction_audit(prediction_id, recorded_at, action, payload_json) VALUES (?, ?, ?, ?)",
            (prediction_id, _utc_now(), "created", json.dumps(row, sort_keys=True)),
        )
        conn.commit()
    return prediction_id


def mark_published(
    db_file: str,
    prediction_id: str,
    channel: str,
    public_slug: str | None = None,
) -> None:
    """Mark a prediction as publicly released for auditable social-media reporting."""
    now = _utc_now()
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            """
            UPDATE predictions
            SET is_published = 1, publish_channel = ?, public_slug = ?
            WHERE prediction_id = ?
            """,
            (channel, public_slug, prediction_id),
        )
        conn.execute(
            "INSERT INTO prediction_audit(prediction_id, recorded_at, action, payload_json) VALUES (?, ?, ?, ?)",
            (
                prediction_id,
                now,
                "published",
                json.dumps({"channel": channel, "public_slug": public_slug}),
            ),
        )
        conn.commit()


def settle_prediction(
    db_file: str,
    prediction_id: str,
    result: str,
    pnl_units: float,
    closing_odds: int | None = None,
    closing_market_probability: float | None = None,
    clv_pct: float | None = None,
) -> None:
    result = result.lower().strip()
    if result not in {"win", "loss", "push", "void"}:
        raise ValueError(f"Unsupported result: {result}")
    now = _utc_now()
    status = "void" if result == "void" else "settled"
    payload: dict[str, Any] = {
        "result": result,
        "pnl_units": pnl_units,
        "closing_odds": closing_odds,
        "closing_market_probability": closing_market_probability,
        "clv_pct": clv_pct,
    }
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            """
            UPDATE predictions
            SET status = ?, result = ?, pnl_units = ?, closing_odds = ?,
                closing_market_probability = ?, clv_pct = ?, settled_at = ?
            WHERE prediction_id = ? AND status = 'open'
            """,
            (
                status, result, pnl_units, closing_odds,
                closing_market_probability, clv_pct, now, prediction_id,
            ),
        )
        conn.execute(
            "INSERT INTO prediction_audit(prediction_id, recorded_at, action, payload_json) VALUES (?, ?, ?, ?)",
            (prediction_id, now, "settled", json.dumps(payload, sort_keys=True)),
        )
        conn.commit()


def performance_summary(db_file: str, *, published_only: bool = False) -> list[dict[str, Any]]:
    where = "WHERE status = 'settled'"
    if published_only:
        where += " AND is_published = 1"
    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT league_id,
                   COUNT(*) AS settled,
                   SUM(CASE WHEN result='win' THEN 1 ELSE 0 END) AS wins,
                   SUM(CASE WHEN result='loss' THEN 1 ELSE 0 END) AS losses,
                   SUM(CASE WHEN result='push' THEN 1 ELSE 0 END) AS pushes,
                   ROUND(SUM(COALESCE(pnl_units, 0)), 3) AS pnl_units,
                   ROUND(AVG(clv_pct), 3) AS avg_clv_pct,
                   ROUND(AVG(model_probability), 4) AS avg_model_probability
            FROM predictions
            {where}
            GROUP BY league_id
            ORDER BY pnl_units DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]
