from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Iterable, Mapping, Optional


SCHEMA_VERSION = "sprint-1-ledger-v1"
DEFAULT_MODEL_VERSION = "market-consensus-v1"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_id(*parts: object) -> str:
    raw = "::".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def init_prediction_ledger(db_file: str) -> None:
    """Create the additive Sprint 1 schema without changing legacy tables."""
    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executescript(
            """
            PRAGMA foreign_keys = ON;

            CREATE TABLE IF NOT EXISTS model_versions (
                model_version_id TEXT PRIMARY KEY,
                model_name TEXT NOT NULL,
                version TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'paper',
                created_at TEXT NOT NULL,
                metadata_json TEXT,
                UNIQUE(model_name, version)
            );

            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                provider_event_id TEXT,
                sport TEXT NOT NULL,
                commence_time TEXT,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(provider, provider_event_id)
            );

            CREATE TABLE IF NOT EXISTS predictions (
                prediction_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL REFERENCES events(event_id),
                model_version_id TEXT NOT NULL REFERENCES model_versions(model_version_id),
                market TEXT NOT NULL,
                selection TEXT NOT NULL,
                point REAL,
                entry_odds INTEGER NOT NULL,
                entry_bookmaker TEXT,
                model_probability REAL,
                market_probability REAL,
                edge_pct REAL,
                signal_tier TEXT,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                latest_snapshot_id TEXT,
                observation_count INTEGER NOT NULL DEFAULT 1,
                tracking_status TEXT NOT NULL DEFAULT 'paper',
                UNIQUE(event_id, model_version_id, market, selection, point)
            );

            CREATE TABLE IF NOT EXISTS results (
                event_id TEXT PRIMARY KEY REFERENCES events(event_id),
                completed INTEGER NOT NULL,
                home_score REAL,
                away_score REAL,
                provider TEXT NOT NULL,
                provider_updated_at TEXT,
                recorded_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settlements (
                prediction_id TEXT PRIMARY KEY REFERENCES predictions(prediction_id),
                result TEXT NOT NULL CHECK(result IN ('WIN', 'LOSS', 'PUSH', 'VOID')),
                pnl_units REAL NOT NULL,
                settled_at TEXT NOT NULL,
                settlement_version TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_predictions_event
                ON predictions(event_id);
            CREATE INDEX IF NOT EXISTS idx_events_sport_status
                ON events(sport, status);
            """
        )
        now = _utc_now()
        conn.execute(
            """
            INSERT OR IGNORE INTO model_versions (
                model_version_id, model_name, version, status, created_at
            ) VALUES (?, ?, ?, 'paper', ?)
            """,
            (
                _stable_id("market-consensus", DEFAULT_MODEL_VERSION),
                "market-consensus",
                DEFAULT_MODEL_VERSION,
                now,
            ),
        )


def record_predictions(
    db_file: str,
    rows: Iterable[Mapping[str, object]],
    model_version: str = DEFAULT_MODEL_VERSION,
    model_name: str = "market-consensus",
) -> tuple[int, int]:
    """Insert canonical paper predictions and count repeat observations."""
    init_prediction_ledger(db_file)
    inserted = 0
    observed = 0
    model_version_id = _stable_id(model_name, model_version)

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        now = _utc_now()
        conn.execute(
            """
            INSERT OR IGNORE INTO model_versions (
                model_version_id, model_name, version, status, created_at
            ) VALUES (?, ?, ?, 'paper', ?)
            """,
            (model_version_id, model_name, model_version, now),
        )

        for row in rows:
            event_id = str(row["event_id"])
            snapshot_time = str(row.get("snapshot_time") or now)
            conn.execute(
                """
                INSERT INTO events (
                    event_id, provider, provider_event_id, sport, commence_time,
                    home_team, away_team, status, created_at, updated_at
                ) VALUES (?, 'the-odds-api', ?, ?, ?, ?, ?, 'scheduled', ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    commence_time=excluded.commence_time,
                    home_team=excluded.home_team,
                    away_team=excluded.away_team,
                    updated_at=excluded.updated_at
                """,
                (
                    event_id,
                    row.get("provider_event_id"),
                    row["sport"],
                    row.get("commence_time"),
                    row.get("home_team") or "",
                    row.get("away_team") or "",
                    snapshot_time,
                    snapshot_time,
                ),
            )

            point = row.get("point")
            prediction_id = _stable_id(
                event_id, model_version_id, row["market"], row["selection"], point
            )
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO predictions (
                    prediction_id, event_id, model_version_id, market, selection,
                    point, entry_odds, entry_bookmaker, model_probability,
                    market_probability, edge_pct, signal_tier, first_seen_at,
                    last_seen_at, latest_snapshot_id, tracking_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'paper')
                """,
                (
                    prediction_id,
                    event_id,
                    model_version_id,
                    row["market"],
                    row["selection"],
                    point,
                    row["odds"],
                    row.get("bookmaker"),
                    row.get("model_probability"),
                    row.get("market_probability"),
                    row.get("edge_pct"),
                    row.get("signal_tier"),
                    snapshot_time,
                    snapshot_time,
                    row.get("snapshot_id"),
                ),
            )
            if cursor.rowcount:
                inserted += 1
            else:
                conn.execute(
                    """
                    UPDATE predictions
                    SET last_seen_at = ?, latest_snapshot_id = ?,
                        observation_count = observation_count + 1
                    WHERE prediction_id = ?
                    """,
                    (snapshot_time, row.get("snapshot_id"), prediction_id),
                )
                observed += 1

    return inserted, observed


def american_profit(odds: int) -> float:
    if odds == 0:
        raise ValueError("American odds cannot be zero")
    return odds / 100.0 if odds > 0 else 100.0 / abs(odds)


def grade_prediction(
    market: str,
    selection: str,
    point: Optional[float],
    home_team: str,
    away_team: str,
    home_score: float,
    away_score: float,
) -> str:
    if market == "h2h":
        if home_score == away_score:
            return "PUSH"
        winner = home_team if home_score > away_score else away_team
        return "WIN" if selection == winner else "LOSS"

    if market == "spreads":
        if point is None or selection not in (home_team, away_team):
            return "VOID"
        selected_score = home_score if selection == home_team else away_score
        opponent_score = away_score if selection == home_team else home_score
        adjusted = selected_score + point
        return "WIN" if adjusted > opponent_score else "LOSS" if adjusted < opponent_score else "PUSH"

    if market == "totals":
        if point is None:
            return "VOID"
        total = home_score + away_score
        if total == point:
            return "PUSH"
        if selection.lower() == "over":
            return "WIN" if total > point else "LOSS"
        if selection.lower() == "under":
            return "WIN" if total < point else "LOSS"
        return "VOID"

    return "VOID"


def settle_completed_event(
    db_file: str,
    event_id: str,
    home_score: float,
    away_score: float,
    provider_updated_at: Optional[str] = None,
) -> int:
    """Upsert a final score and idempotently settle every prediction."""
    init_prediction_ledger(db_file)
    now = _utc_now()
    settled = 0

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        event = conn.execute(
            "SELECT * FROM events WHERE event_id = ?", (event_id,)
        ).fetchone()
        if event is None:
            return 0

        conn.execute(
            """
            INSERT INTO results (
                event_id, completed, home_score, away_score, provider,
                provider_updated_at, recorded_at
            ) VALUES (?, 1, ?, ?, 'the-odds-api', ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                completed=1, home_score=excluded.home_score,
                away_score=excluded.away_score,
                provider_updated_at=excluded.provider_updated_at,
                recorded_at=excluded.recorded_at
            """,
            (event_id, home_score, away_score, provider_updated_at, now),
        )
        conn.execute(
            "UPDATE events SET status = 'completed', updated_at = ? WHERE event_id = ?",
            (now, event_id),
        )

        predictions = conn.execute(
            "SELECT * FROM predictions WHERE event_id = ?", (event_id,)
        ).fetchall()
        for prediction in predictions:
            result = grade_prediction(
                prediction["market"],
                prediction["selection"],
                prediction["point"],
                event["home_team"],
                event["away_team"],
                home_score,
                away_score,
            )
            pnl = american_profit(prediction["entry_odds"]) if result == "WIN" else -1.0 if result == "LOSS" else 0.0
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO settlements (
                    prediction_id, result, pnl_units, settled_at, settlement_version
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (prediction["prediction_id"], result, pnl, now, SCHEMA_VERSION),
            )
            settled += cursor.rowcount

    return settled
