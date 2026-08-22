from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from .leagues import list_leagues


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _league_by_provider_sport() -> dict[str, str]:
    return {league.odds_api_key: league.code for league in list_leagues(active_only=False)}


def _american_profit(odds: int | None) -> float:
    if odds is None or odds == 0:
        return 0.0
    return odds / 100.0 if odds > 0 else 100.0 / abs(odds)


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
    provider_event_id: str | None = None
    data_mode: str = "historical"
    source_type: str = "model"


def record_prediction(db_file: str, prediction: Prediction) -> str:
    """Append one immutable prediction to the canonical ledger."""
    prediction_id = str(uuid.uuid4())
    row = {"prediction_id": prediction_id, "created_at": _utc_now(), **prediction.__dict__}
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            """
            INSERT INTO predictions (
                prediction_id, created_at, prediction_time, league_id, event_id,
                commence_time, home_team, away_team, market, selection, point,
                model_probability, market_probability, edge_pct, offered_odds,
                bookmaker, model_name, model_version, feature_version,
                confidence_score, recommendation, stake_units, rationale,
                provider_event_id, data_mode, source_type
            ) VALUES (
                :prediction_id, :created_at, :prediction_time, :league_id, :event_id,
                :commence_time, :home_team, :away_team, :market, :selection, :point,
                :model_probability, :market_probability, :edge_pct, :offered_odds,
                :bookmaker, :model_name, :model_version, :feature_version,
                :confidence_score, :recommendation, :stake_units, :rationale,
                :provider_event_id, :data_mode, :source_type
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


def record_market_signals(
    db_file: str,
    rows: Iterable[Mapping[str, object]],
    *,
    model_name: str = "market-consensus",
    model_version: str = "market-consensus-v2",
    data_mode: str = "live_paper",
) -> tuple[int, int]:
    """Write live market signals into the same ledger used by model predictions."""
    league_map = _league_by_provider_sport()
    inserted = 0
    skipped = 0
    for row in rows:
        try:
            sport = str(row.get("sport") or "")
            prediction = Prediction(
                league_id=league_map.get(sport, sport.upper()),
                event_id=str(row["event_id"]),
                provider_event_id=(str(row.get("provider_event_id")) if row.get("provider_event_id") else None),
                commence_time=(str(row.get("commence_time")) if row.get("commence_time") else None),
                home_team=(str(row.get("home_team")) if row.get("home_team") else None),
                away_team=(str(row.get("away_team")) if row.get("away_team") else None),
                market=str(row["market"]),
                selection=str(row["selection"]),
                point=(float(row["point"]) if row.get("point") is not None else None),
                model_probability=float(row.get("model_probability") or row.get("consensus_prob") or 0.0),
                market_probability=(float(row.get("market_probability") or row.get("implied_prob")) if (row.get("market_probability") is not None or row.get("implied_prob") is not None) else None),
                edge_pct=(float(row["edge_pct"]) if row.get("edge_pct") is not None else None),
                offered_odds=(int(row["odds"]) if row.get("odds") is not None else None),
                bookmaker=(str(row.get("bookmaker")) if row.get("bookmaker") else None),
                model_name=model_name,
                model_version=model_version,
                feature_version="market-snapshot-v1",
                prediction_time=str(row.get("snapshot_time") or _utc_now()),
                confidence_score=(float(row.get("edge_pct") or 0.0)),
                recommendation=str(row.get("signal_tier") or "TRACK"),
                stake_units=0.0,
                rationale=(str(row.get("notes")) if row.get("notes") else None),
                data_mode=data_mode,
                source_type="market_signal",
            )
            record_prediction(db_file, prediction)
            inserted += 1
        except sqlite3.IntegrityError:
            skipped += 1
    return inserted, skipped


def mark_published(db_file: str, prediction_id: str, channel: str, public_slug: str | None = None) -> None:
    now = _utc_now()
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            "UPDATE predictions SET is_published=1, publish_channel=?, public_slug=? WHERE prediction_id=?",
            (channel, public_slug, prediction_id),
        )
        conn.execute(
            "INSERT INTO prediction_audit(prediction_id, recorded_at, action, payload_json) VALUES (?, ?, ?, ?)",
            (prediction_id, now, "published", json.dumps({"channel": channel, "public_slug": public_slug})),
        )
        conn.commit()


def _grade(market: str, selection: str, point: float | None, home: str, away: str, home_score: float, away_score: float) -> str:
    if market == "h2h":
        if home_score == away_score:
            return "push"
        winner = home if home_score > away_score else away
        return "win" if selection == winner else "loss"
    if market == "spreads":
        if point is None or selection not in (home, away):
            return "void"
        selected = home_score if selection == home else away_score
        opponent = away_score if selection == home else home_score
        adjusted = selected + point
        return "win" if adjusted > opponent else "loss" if adjusted < opponent else "push"
    if market == "totals":
        if point is None:
            return "void"
        total = home_score + away_score
        if total == point:
            return "push"
        if selection.lower() == "over":
            return "win" if total > point else "loss"
        if selection.lower() == "under":
            return "win" if total < point else "loss"
    return "void"


def settle_provider_event(
    db_file: str,
    provider_event_id: str,
    home_team: str,
    away_team: str,
    home_score: float,
    away_score: float,
) -> int:
    """Settle every open live prediction tied to one provider event."""
    now = _utc_now()
    settled = 0
    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM predictions WHERE provider_event_id=? AND status='open' AND data_mode IN ('live_paper','published')",
            (provider_event_id,),
        ).fetchall()
        for row in rows:
            result = _grade(row["market"], row["selection"], row["point"], home_team, away_team, home_score, away_score)
            pnl = _american_profit(row["offered_odds"]) if result == "win" else -1.0 if result == "loss" else 0.0
            status = "void" if result == "void" else "settled"
            conn.execute(
                "UPDATE predictions SET status=?, result=?, pnl_units=?, settled_at=? WHERE prediction_id=?",
                (status, result, pnl, now, row["prediction_id"]),
            )
            conn.execute(
                "INSERT INTO prediction_audit(prediction_id, recorded_at, action, payload_json) VALUES (?, ?, 'settled', ?)",
                (row["prediction_id"], now, json.dumps({"result": result, "pnl_units": pnl})),
            )
            settled += 1
        conn.commit()
    return settled


def performance_summary(db_file: str, *, published_only: bool = False, data_mode: str | None = None) -> list[dict[str, Any]]:
    clauses = ["status = 'settled'"]
    params: list[object] = []
    if published_only:
        clauses.append("is_published = 1")
    if data_mode:
        clauses.append("data_mode = ?")
        params.append(data_mode)
    where = " AND ".join(clauses)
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
            WHERE {where}
            GROUP BY league_id
            ORDER BY pnl_units DESC
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]
