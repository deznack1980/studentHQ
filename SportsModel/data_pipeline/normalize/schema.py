from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

# Additive/idempotent migrations for the normalized football data store, in
# the same style as SportsModel/migrations.py: each version is applied at
# most once, tracked in normalization_migrations, and later versions may
# only add, never drop or destructively alter. This is a SEPARATE database
# file (data/normalized/football.db, gitignored/regenerable) from the
# canonical prediction ledger -- it never touches sports_intelligence.db.
NORMALIZATION_MIGRATIONS: tuple[tuple[int, str, str], ...] = (
    (1, "canonical_football_entities", """
        CREATE TABLE IF NOT EXISTS raw_source_files (
            raw_source_file_id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            source_url TEXT NOT NULL,
            league TEXT NOT NULL,
            dataset_type TEXT NOT NULL,
            file_path TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            trust_status TEXT NOT NULL,
            license TEXT,
            registered_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS teams (
            team_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            current_name TEXT NOT NULL,
            current_code TEXT,
            conference TEXT,
            division TEXT
        );

        CREATE TABLE IF NOT EXISTS team_aliases (
            alias TEXT NOT NULL,
            league_id TEXT NOT NULL,
            team_id TEXT NOT NULL REFERENCES teams(team_id),
            valid_from_season INTEGER,
            valid_to_season INTEGER,
            source_of_alias TEXT,
            PRIMARY KEY (alias, league_id)
        );

        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            season INTEGER NOT NULL,
            week INTEGER,
            season_type TEXT,
            commence_time TEXT NOT NULL,
            home_team_id TEXT NOT NULL REFERENCES teams(team_id),
            away_team_id TEXT NOT NULL REFERENCES teams(team_id),
            neutral_site INTEGER NOT NULL DEFAULT 0,
            venue TEXT,
            home_score INTEGER,
            away_score INTEGER,
            is_final INTEGER NOT NULL DEFAULT 0,
            source_native_game_id TEXT,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_games_league_season ON games(league_id, season, week);
        CREATE INDEX IF NOT EXISTS idx_games_commence ON games(commence_time);

        CREATE TABLE IF NOT EXISTS players (
            player_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            full_name TEXT NOT NULL,
            position TEXT,
            source_native_player_id TEXT,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rosters (
            roster_entry_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            player_id TEXT NOT NULL REFERENCES players(player_id),
            team_id TEXT NOT NULL REFERENCES teams(team_id),
            season INTEGER NOT NULL,
            week INTEGER,
            status TEXT,
            jersey_number TEXT,
            depth_chart_position TEXT,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL,
            UNIQUE(player_id, team_id, season, week)
        );

        CREATE TABLE IF NOT EXISTS plays (
            play_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            game_id TEXT NOT NULL REFERENCES games(game_id),
            offense_team_id TEXT REFERENCES teams(team_id),
            defense_team_id TEXT REFERENCES teams(team_id),
            quarter INTEGER,
            down INTEGER,
            distance INTEGER,
            yard_line INTEGER,
            play_type TEXT,
            yards_gained REAL,
            epa REAL,
            is_scoring_play INTEGER,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            raw_row_ref TEXT,
            normalized_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_plays_game ON plays(game_id);

        CREATE TABLE IF NOT EXISTS player_game_stats (
            player_game_stat_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            game_id TEXT NOT NULL REFERENCES games(game_id),
            player_id TEXT,
            team_id TEXT REFERENCES teams(team_id),
            passing_yards REAL, rushing_yards REAL, receiving_yards REAL,
            passing_tds REAL, rushing_tds REAL, receiving_tds REAL,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL,
            UNIQUE(game_id, player_id)
        );
        CREATE INDEX IF NOT EXISTS idx_player_game_stats_game ON player_game_stats(game_id);

        CREATE TABLE IF NOT EXISTS team_game_stats (
            team_game_stat_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            game_id TEXT NOT NULL REFERENCES games(game_id),
            team_id TEXT NOT NULL REFERENCES teams(team_id),
            is_home INTEGER NOT NULL,
            total_plays INTEGER,
            total_yards REAL,
            epa_per_play REAL,
            derived_from TEXT NOT NULL,           -- 'plays' -- never raw-ingested, always derived
            computed_at TEXT NOT NULL,
            UNIQUE(game_id, team_id)
        );

        CREATE TABLE IF NOT EXISTS snap_counts (
            snap_count_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            game_id TEXT NOT NULL REFERENCES games(game_id),
            player_id TEXT,
            team_id TEXT REFERENCES teams(team_id),
            offense_snaps REAL, offense_pct REAL,
            defense_snaps REAL, defense_pct REAL,
            st_snaps REAL, st_pct REAL,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL,
            UNIQUE(game_id, player_id)
        );

        CREATE TABLE IF NOT EXISTS injuries (
            injury_report_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            player_id TEXT,
            team_id TEXT REFERENCES teams(team_id),
            season INTEGER NOT NULL, week INTEGER NOT NULL, game_type TEXT,
            report_status TEXT, practice_status TEXT,
            known_at TEXT NOT NULL,
            known_at_is_approximated INTEGER NOT NULL DEFAULT 0,
            approximation_method TEXT,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL,
            UNIQUE(player_id, season, week, game_type)
        );

        CREATE TABLE IF NOT EXISTS depth_charts (
            depth_chart_entry_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL,
            team_id TEXT NOT NULL REFERENCES teams(team_id),
            player_id TEXT,
            position_group TEXT, position_slot TEXT, depth_rank INTEGER,
            known_at TEXT NOT NULL,
            known_at_is_approximated INTEGER NOT NULL DEFAULT 0,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL,
            UNIQUE(team_id, player_id, position_slot, known_at)
        );

        CREATE TABLE IF NOT EXISTS rankings (
            ranking_id TEXT PRIMARY KEY,
            league_id TEXT NOT NULL, poll_name TEXT NOT NULL,
            season INTEGER NOT NULL, week INTEGER NOT NULL,
            team_id TEXT NOT NULL REFERENCES teams(team_id),
            rank INTEGER,
            published_at TEXT NOT NULL,
            known_at_is_approximated INTEGER NOT NULL DEFAULT 0,
            raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
            normalized_at TEXT NOT NULL,
            UNIQUE(league_id, poll_name, season, week, team_id)
        );

        CREATE TABLE IF NOT EXISTS quarantine (
            quarantine_id TEXT PRIMARY KEY,
            entity TEXT NOT NULL,
            league TEXT NOT NULL,
            reason TEXT NOT NULL,
            raw_source_file_id TEXT NOT NULL,
            row_index INTEGER NOT NULL,
            row_payload_json TEXT NOT NULL,
            quarantined_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_quarantine_entity ON quarantine(entity, reason);
    """),
    (2, "feature_store", """
        CREATE TABLE IF NOT EXISTS feature_store (
            feature_row_id TEXT PRIMARY KEY,
            feature_set_version TEXT NOT NULL,
            league_id TEXT NOT NULL,
            target_game_id TEXT NOT NULL REFERENCES games(game_id),
            target_team_id TEXT REFERENCES teams(team_id),
            opponent_team_id TEXT REFERENCES teams(team_id),
            data_cutoff_at TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            feature_name TEXT NOT NULL,
            feature_value TEXT,
            feature_value_type TEXT NOT NULL,
            source_entity TEXT NOT NULL,
            source_record_ref TEXT,
            source_known_at TEXT NOT NULL,
            eligibility_class TEXT NOT NULL,
            transformation_name TEXT NOT NULL,
            transformation_version TEXT NOT NULL,
            UNIQUE(feature_set_version, target_game_id, target_team_id, feature_name, source_entity, source_record_ref)
        );
        CREATE INDEX IF NOT EXISTS idx_feature_store_target ON feature_store(feature_set_version, target_game_id);

        CREATE TABLE IF NOT EXISTS dataset_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            dataset_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            leagues_json TEXT NOT NULL,
            seasons_json TEXT NOT NULL,
            feature_set_version TEXT NOT NULL,
            canonical_schema_version INTEGER NOT NULL,
            source_provenance_json TEXT NOT NULL,
            row_count INTEGER NOT NULL,
            quarantine_count INTEGER NOT NULL,
            cutoff_policy_version TEXT NOT NULL,
            git_commit_sha TEXT
        );
    """),
    (3, "plays_turnover_flag_and_team_game_stats_derived_metrics", """
        ALTER TABLE plays ADD COLUMN is_turnover INTEGER;
        ALTER TABLE team_game_stats ADD COLUMN turnovers INTEGER;
        ALTER TABLE team_game_stats ADD COLUMN turnovers_forced INTEGER;
        ALTER TABLE team_game_stats ADD COLUMN success_rate REAL;
        ALTER TABLE team_game_stats ADD COLUMN explosive_play_rate REAL;
        ALTER TABLE team_game_stats ADD COLUMN third_down_conversion_rate REAL;
    """),
    (4, "team_lookup_indexes", """
        CREATE INDEX IF NOT EXISTS idx_games_home_team ON games(home_team_id, season);
        CREATE INDEX IF NOT EXISTS idx_games_away_team ON games(away_team_id, season);
        CREATE INDEX IF NOT EXISTS idx_team_game_stats_team ON team_game_stats(team_id);
        CREATE INDEX IF NOT EXISTS idx_plays_offense_team ON plays(offense_team_id);
        CREATE INDEX IF NOT EXISTS idx_plays_defense_team ON plays(defense_team_id);
        CREATE INDEX IF NOT EXISTS idx_injuries_team ON injuries(team_id);
        CREATE INDEX IF NOT EXISTS idx_depth_charts_team ON depth_charts(team_id);
        CREATE INDEX IF NOT EXISTS idx_rosters_team ON rosters(team_id);
        CREATE INDEX IF NOT EXISTS idx_snap_counts_team ON snap_counts(team_id);
        CREATE INDEX IF NOT EXISTS idx_snap_counts_game ON snap_counts(game_id);
    """),
    (5, "quarantine_dedup_index", """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_quarantine_dedup
            ON quarantine(entity, raw_source_file_id, row_index, reason);
    """),
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_migration_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS normalization_migrations "
        "(version INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, applied_at TEXT NOT NULL)"
    )


def apply_normalization_schema(db_file: str) -> list[int]:
    applied: list[int] = []
    with closing(sqlite3.connect(db_file)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _ensure_migration_table(conn)
        existing = {row[0] for row in conn.execute("SELECT version FROM normalization_migrations")}
        for version, name, sql in NORMALIZATION_MIGRATIONS:
            if version in existing:
                continue
            with conn:
                conn.executescript(sql)
                conn.execute(
                    "INSERT INTO normalization_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, _utc_now()),
                )
            applied.append(version)
        conn.commit()
    return applied
