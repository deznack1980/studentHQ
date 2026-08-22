from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from .leagues import list_leagues


MIGRATIONS: tuple[tuple[int, str, str], ...] = (
    (
        1,
        "unified_league_foundation",
        """
        CREATE TABLE IF NOT EXISTS leagues (
            league_id TEXT PRIMARY KEY,
            sport TEXT NOT NULL,
            display_name TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS teams (
            team_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL REFERENCES leagues(league_id),
            provider TEXT NOT NULL,
            provider_team_id TEXT NOT NULL,
            canonical_name TEXT NOT NULL,
            abbreviation TEXT,
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(league_id, provider, provider_team_id)
        );

        CREATE TABLE IF NOT EXISTS provider_events (
            provider TEXT NOT NULL,
            provider_event_id TEXT NOT NULL,
            event_id TEXT NOT NULL REFERENCES events(event_id),
            league_id TEXT NOT NULL REFERENCES leagues(league_id),
            observed_at TEXT NOT NULL,
            PRIMARY KEY(provider, provider_event_id)
        );

        CREATE TABLE IF NOT EXISTS data_ingestion_runs (
            ingestion_run_id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            league_id TEXT NOT NULL REFERENCES leagues(league_id),
            dataset TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL CHECK(status IN ('running', 'succeeded', 'failed')),
            rows_received INTEGER NOT NULL DEFAULT 0,
            error_message TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_teams_league
            ON teams(league_id, active);
        CREATE INDEX IF NOT EXISTS idx_provider_events_event
            ON provider_events(event_id);
        CREATE INDEX IF NOT EXISTS idx_ingestion_provider_dataset
            ON data_ingestion_runs(provider, league_id, dataset, started_at);
        """,
    ),
    (
        2,
        "prediction_ledger_and_publishing",
        """
        CREATE TABLE IF NOT EXISTS predictions (
            prediction_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            prediction_time TEXT NOT NULL,
            league_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            commence_time TEXT,
            home_team TEXT,
            away_team TEXT,
            market TEXT NOT NULL,
            selection TEXT NOT NULL,
            point REAL,
            model_probability REAL NOT NULL,
            market_probability REAL,
            edge_pct REAL,
            offered_odds INTEGER,
            bookmaker TEXT,
            model_name TEXT NOT NULL,
            model_version TEXT NOT NULL,
            feature_version TEXT,
            confidence_score REAL,
            recommendation TEXT NOT NULL DEFAULT 'TRACK',
            stake_units REAL NOT NULL DEFAULT 0,
            is_published INTEGER NOT NULL DEFAULT 0 CHECK(is_published IN (0, 1)),
            publish_channel TEXT,
            public_slug TEXT,
            rationale TEXT,
            status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','settled','void')),
            result TEXT CHECK(result IN ('win','loss','push','void') OR result IS NULL),
            pnl_units REAL,
            closing_odds INTEGER,
            closing_market_probability REAL,
            clv_pct REAL,
            settled_at TEXT,
            UNIQUE(event_id, market, selection, point, model_version, prediction_time)
        );

        CREATE TABLE IF NOT EXISTS prediction_audit (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            prediction_id TEXT NOT NULL REFERENCES predictions(prediction_id),
            recorded_at TEXT NOT NULL,
            action TEXT NOT NULL,
            payload_json TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_predictions_time
            ON predictions(prediction_time DESC);
        CREATE INDEX IF NOT EXISTS idx_predictions_league_status
            ON predictions(league_id, status, prediction_time DESC);
        CREATE INDEX IF NOT EXISTS idx_predictions_publish
            ON predictions(is_published, publish_channel, prediction_time DESC);
        CREATE INDEX IF NOT EXISTS idx_predictions_model
            ON predictions(model_name, model_version, prediction_time DESC);
        CREATE INDEX IF NOT EXISTS idx_prediction_audit_prediction
            ON prediction_audit(prediction_id, recorded_at);
        """,
    ),
    (
        3,
        "prediction_modes_and_provider_ids",
        """
        ALTER TABLE predictions ADD COLUMN provider_event_id TEXT;
        ALTER TABLE predictions ADD COLUMN data_mode TEXT NOT NULL DEFAULT 'historical';
        ALTER TABLE predictions ADD COLUMN source_type TEXT NOT NULL DEFAULT 'model';
        CREATE INDEX IF NOT EXISTS idx_predictions_provider_event
            ON predictions(provider_event_id, status);
        CREATE INDEX IF NOT EXISTS idx_predictions_mode
            ON predictions(data_mode, is_published, prediction_time DESC);
        """,
    ),
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_migration_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            applied_at TEXT NOT NULL
        )
        """
    )


def _seed_leagues(conn: sqlite3.Connection) -> None:
    now = _utc_now()
    conn.executemany(
        """
        INSERT INTO leagues(league_id, sport, display_name, active, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(league_id) DO UPDATE SET
            sport = excluded.sport,
            display_name = excluded.display_name,
            active = excluded.active
        """,
        [
            (league.code, league.sport, league.code, int(league.active), now)
            for league in list_leagues(active_only=False)
        ],
    )


def current_schema_version(db_file: str) -> int:
    with closing(sqlite3.connect(db_file)) as conn:
        _ensure_migration_table(conn)
        row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
        ).fetchone()
        conn.commit()
        return int(row[0])


def apply_migrations(db_file: str) -> list[int]:
    """Apply additive, ordered migrations and return versions applied this run."""
    applied: list[int] = []
    with closing(sqlite3.connect(db_file)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _ensure_migration_table(conn)
        existing = {
            row[0] for row in conn.execute("SELECT version FROM schema_migrations")
        }
        for version, name, sql in MIGRATIONS:
            if version in existing:
                continue
            with conn:
                conn.executescript(sql)
                conn.execute(
                    """
                    INSERT INTO schema_migrations(version, name, applied_at)
                    VALUES (?, ?, ?)
                    """,
                    (version, name, _utc_now()),
                )
            applied.append(version)
        _seed_leagues(conn)
        conn.commit()
    return applied
