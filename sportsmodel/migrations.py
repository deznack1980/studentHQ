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
