from __future__ import annotations

import sqlite3
from contextlib import closing

import pandas as pd

from .common import NormalizeSummary, load_native_game_id_lookup, new_id, utc_now
from .identity import build_canonical_game_id, ncaaf_player_id, ncaaf_team_id
from .lineage import register_raw_source_file
from .quarantine import QuarantinedRow, quarantine_rows_batch

LEAGUE = "NCAAF"


def _iso_utc(value: str) -> str:
    # CFBD publishes start_date already as UTC with a trailing 'Z'.
    return str(value).replace("Z", "+00:00")


def _num(value):
    return None if pd.isna(value) else float(value)


def load_team_name_lookup(db_file: str) -> dict[str, str]:
    """team display name -> canonical team_id, built from the teams table
    (populated by normalize_games). NCAAF rosters/PBP/player_stats identify
    teams by name text, not the numeric CFBD id schedules uses directly."""
    with closing(sqlite3.connect(db_file)) as conn:
        rows = conn.execute(
            "SELECT current_name, team_id FROM teams WHERE league_id = ?", (LEAGUE,)
        ).fetchall()
    return {name: team_id for name, team_id in rows}


def normalize_games(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    game_rows: list[tuple] = []
    team_rows: dict[str, tuple] = {}
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        native_game_id = row.get("game_id")
        season, week = row.get("season"), row.get("week")
        home_id, away_id, home_team, away_team, start_date = (
            row.get("home_id"), row.get("away_id"), row.get("home_team"),
            row.get("away_team"), row.get("start_date"),
        )
        if any(pd.isna(v) for v in (native_game_id, season, home_id, away_id, home_team, away_team, start_date)):
            quarantined.append(QuarantinedRow("games", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue

        commence_time = _iso_utc(start_date)
        home_team_id, away_team_id = ncaaf_team_id(home_id), ncaaf_team_id(away_id)
        team_rows.setdefault(home_team_id, (home_team_id, LEAGUE, str(home_team), None))
        team_rows.setdefault(away_team_id, (away_team_id, LEAGUE, str(away_team), None))

        week_val = None if pd.isna(week) else int(week)
        game_id = build_canonical_game_id(LEAGUE, int(season), week_val, home_team_id, away_team_id, commence_time)
        home_score = None if pd.isna(row.get("home_points")) else int(row["home_points"])
        away_score = None if pd.isna(row.get("away_points")) else int(row["away_points"])

        game_rows.append((
            game_id, LEAGUE, int(season), week_val, row.get("season_type"), commence_time,
            home_team_id, away_team_id, int(bool(row.get("neutral_site"))), row.get("venue"),
            home_score, away_score, int(bool(row.get("completed"))),
            str(int(native_game_id)), raw_source_file_id, utc_now(),
        ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executemany(
            "INSERT INTO teams (team_id, league_id, current_name, current_code) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(team_id) DO NOTHING",
            list(team_rows.values()),
        )
        conn.executemany(
            """
            INSERT INTO games (
                game_id, league_id, season, week, season_type, commence_time,
                home_team_id, away_team_id, neutral_site, venue,
                home_score, away_score, is_final, source_native_game_id,
                raw_source_file_id, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id) DO UPDATE SET
                home_score=excluded.home_score, away_score=excluded.away_score,
                is_final=excluded.is_final, normalized_at=excluded.normalized_at
            """,
            game_rows,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("games", len(df), len(game_rows), len(quarantined))


def normalize_rosters(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    team_lookup = load_team_name_lookup(db_file)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    player_rows: dict[str, tuple] = {}
    roster_rows: list[tuple] = []
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        athlete_id, team, season = row.get("athlete_id"), row.get("team"), row.get("season")
        first, last = row.get("first_name"), row.get("last_name")
        if pd.isna(athlete_id) or pd.isna(team) or pd.isna(season) or (pd.isna(first) and pd.isna(last)):
            quarantined.append(QuarantinedRow("rosters", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue
        team_id = team_lookup.get(str(team))
        if team_id is None:
            quarantined.append(QuarantinedRow("rosters", LEAGUE, "unresolved_team_name",
                                               raw_source_file_id, int(idx), {"team": str(team)}))
            continue

        player_id = ncaaf_player_id(athlete_id)
        full_name = " ".join(str(x) for x in (first, last) if pd.notna(x))
        player_rows[player_id] = (player_id, LEAGUE, full_name, row.get("position"), str(int(athlete_id)),
                                   raw_source_file_id, utc_now())
        roster_rows.append((new_id(), LEAGUE, player_id, team_id, int(season), None, None,
                             row.get("jersey"), row.get("position"), raw_source_file_id, utc_now()))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            "INSERT INTO players (player_id, league_id, full_name, position, source_native_player_id, "
            "raw_source_file_id, normalized_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(player_id) DO UPDATE SET full_name=excluded.full_name, position=excluded.position",
            list(player_rows.values()),
        )
        conn.executemany(
            "INSERT INTO rosters (roster_entry_id, league_id, player_id, team_id, season, week, "
            "status, jersey_number, depth_chart_position, raw_source_file_id, normalized_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(player_id, team_id, season, week) DO UPDATE SET status=excluded.status",
            roster_rows,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("rosters", len(df), len(roster_rows), len(quarantined))


def normalize_plays(db_file: str, raw_parquet_path: str) -> NormalizeSummary:
    """Note: unlike rosters/player_stats (team given as a display-name
    string), this PBP source's pos_team/def_pos_team columns are CFBD's own
    numeric team ids (confirmed by inspecting real values, e.g. 2390) --
    the same namespace schedules' home_id/away_id use, so these resolve
    directly via ncaaf_team_id() rather than the name lookup."""
    raw_source_file_id = register_raw_source_file(db_file, raw_parquet_path)
    game_lookup = load_native_game_id_lookup(db_file, LEAGUE)
    df = pd.read_parquet(raw_parquet_path)

    rows_to_insert = []
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        native_game_id = row.get("game_id")
        # NOTE: this source's "id" column is NOT a per-play key -- it's
        # identical to game_id for every play in that game (confirmed:
        # 137,046 rows collapse to 840 distinct "id" values, one per game).
        # "game_play_number" is the real unique-per-game play sequence
        # (confirmed 0 duplicate (game_id, game_play_number) pairs).
        play_id_native = row.get("game_play_number")
        if pd.isna(native_game_id) or pd.isna(play_id_native):
            quarantined.append(QuarantinedRow("plays", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), {}))
            continue
        game_id = game_lookup.get(str(int(native_game_id)))
        if game_id is None:
            quarantined.append(QuarantinedRow("plays", LEAGUE, "unresolved_game_id", raw_source_file_id, int(idx),
                                               {"native_game_id": str(native_game_id)}))
            continue

        pos_team, def_team = row.get("pos_team"), row.get("def_pos_team")
        offense_team_id = ncaaf_team_id(pos_team) if pd.notna(pos_team) else None
        defense_team_id = ncaaf_team_id(def_team) if pd.notna(def_team) else None
        play_id = f"{game_id}::{int(play_id_native)}"

        rows_to_insert.append((
            play_id, LEAGUE, game_id, offense_team_id, defense_team_id,
            None if pd.isna(row.get("period")) else int(row["period"]),
            None if pd.isna(row.get("down")) else int(row["down"]),
            None if pd.isna(row.get("distance")) else int(row["distance"]),
            None if pd.isna(row.get("start.yardsToEndzone")) else int(row["start.yardsToEndzone"]),
            row.get("playType") if pd.notna(row.get("playType")) else None,
            _num(row.get("statYardage")),
            _num(row.get("EPA")),
            None if pd.isna(row.get("scoringPlay")) else int(bool(row["scoringPlay"])),
            raw_source_file_id, str(int(play_id_native)), utc_now(),
        ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO plays (
                play_id, league_id, game_id, offense_team_id, defense_team_id,
                quarter, down, distance, yard_line, play_type, yards_gained,
                epa, is_scoring_play, raw_source_file_id, raw_row_ref, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(play_id) DO NOTHING
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("plays", len(df), len(rows_to_insert), len(quarantined))


_STAT_ACTIONS = (
    ("rush_player_id", "rush_yds", "rushing_yards"),
    ("reception_player_id", "reception_yds", "receiving_yards"),
    ("completion_player_id", "completion_yds", "passing_yards"),
)


def normalize_player_game_stats(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    """cfbfastR's `player_stats` file is play-level, not pre-aggregated (confirmed
    by inspecting the raw columns: play_id/drive_id/down/distance alongside
    per-action player-id columns), unlike nflverse's already-aggregated file.
    This aggregates rushing/receiving/passing yardage per player per game --
    a deliberately simplified first pass (three stat categories, not the full
    action set), consistent with the "promote what's stable" approach used
    for `plays`.
    """
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    game_lookup = load_native_game_id_lookup(db_file, LEAGUE)
    team_lookup = load_team_name_lookup(db_file)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    per_player: dict[tuple[str, str], dict] = {}
    quarantined: list[QuarantinedRow] = []
    unresolved_games: set = set()

    for idx, row in df.iterrows():
        native_game_id, team = row.get("game_id"), row.get("team")
        if pd.isna(native_game_id):
            continue
        game_id = game_lookup.get(str(int(native_game_id)))
        if game_id is None:
            unresolved_games.add(str(native_game_id))
            continue
        team_id = team_lookup.get(str(team)) if pd.notna(team) else None

        for id_col, yds_col, stat_field in _STAT_ACTIONS:
            player_id_native = row.get(id_col)
            if pd.isna(player_id_native):
                continue
            player_id = ncaaf_player_id_from_stat_ref(str(player_id_native))
            key = (game_id, player_id)
            entry = per_player.setdefault(key, {
                "team_id": team_id, "passing_yards": 0.0, "rushing_yards": 0.0, "receiving_yards": 0.0,
            })
            yards = row.get(yds_col)
            if pd.notna(yards):
                entry[stat_field] += float(yards)

    for native_game_id in unresolved_games:
        quarantined.append(QuarantinedRow("player_game_stats", LEAGUE, "unresolved_game_id",
                                           raw_source_file_id, -1, {"native_game_id": native_game_id}))

    rows_to_insert = [
        (
            new_id(), LEAGUE, game_id, player_id, entry["team_id"],
            entry["passing_yards"] or None, entry["rushing_yards"] or None, entry["receiving_yards"] or None,
            None, None, None, raw_source_file_id, utc_now(),
        )
        for (game_id, player_id), entry in per_player.items()
    ]

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO player_game_stats (
                player_game_stat_id, league_id, game_id, player_id, team_id,
                passing_yards, rushing_yards, receiving_yards,
                passing_tds, rushing_tds, receiving_tds,
                raw_source_file_id, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id, player_id) DO NOTHING
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("player_game_stats", len(df), len(rows_to_insert), len(quarantined))


def ncaaf_player_id_from_stat_ref(raw_player_id: str) -> str:
    """player_stats' *_player_id columns are ESPN athlete ids -- confirmed a
    different id namespace than rosters' `athlete_id` (CFBD's own id), so
    these are kept distinguishable rather than assumed to be the same player
    identity space."""
    return f"NCAAF-ESPN-{raw_player_id}"


def derive_team_game_stats(db_file: str) -> NormalizeSummary:
    """Derived from already-normalized `plays` -- same rationale as NFL: no
    per-team-per-game stat file exists from any confirmed NCAAF source."""
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row
        agg_rows = conn.execute(
            """
            SELECT g.game_id, g.home_team_id, g.away_team_id,
                   p.offense_team_id, COUNT(*) n, SUM(p.yards_gained) total_yards, AVG(p.epa) epa_per_play
            FROM games g JOIN plays p ON p.game_id = g.game_id
            WHERE g.league_id = ? AND p.offense_team_id IS NOT NULL
            GROUP BY g.game_id, p.offense_team_id
            """,
            (LEAGUE,),
        ).fetchall()
        rows_to_insert = [
            (
                new_id(), LEAGUE, r["game_id"], r["offense_team_id"],
                int(r["offense_team_id"] == r["home_team_id"]),
                r["n"], r["total_yards"], r["epa_per_play"], "plays", utc_now(),
            )
            for r in agg_rows
        ]
        with conn:
            conn.executemany(
                """
                INSERT INTO team_game_stats (
                    team_game_stat_id, league_id, game_id, team_id, is_home,
                    total_plays, total_yards, epa_per_play, derived_from, computed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, team_id) DO UPDATE SET
                    total_plays=excluded.total_plays, total_yards=excluded.total_yards,
                    epa_per_play=excluded.epa_per_play, computed_at=excluded.computed_at
                """,
                rows_to_insert,
            )
    return NormalizeSummary("team_game_stats", len(agg_rows), len(rows_to_insert), 0)
