from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from .common import (
    NormalizeSummary,
    derive_team_game_stats as _shared_derive_team_game_stats,
    load_game_lookup,
    load_native_game_id_lookup,
    new_id,
    utc_now,
)
from .identity import build_canonical_game_id, nfl_player_id, nfl_team_id
from .lineage import register_raw_source_file
from .quarantine import QuarantinedRow, quarantine_rows_batch

LEAGUE = "NFL"

# nflverse publishes gameday/gametime in US/Eastern (documented convention for
# NFL scheduling); converted to UTC here rather than left ambiguous, per the
# "normalize timestamps to timezone-aware UTC" requirement.
_EASTERN = ZoneInfo("America/New_York")


def _nfl_kickoff_utc(gameday: str, gametime: str) -> str | None:
    try:
        naive = datetime.strptime(f"{gameday} {gametime}", "%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return None
    aware_eastern = naive.replace(tzinfo=_EASTERN)
    return aware_eastern.astimezone(ZoneInfo("UTC")).isoformat()


def _num(value):
    return None if pd.isna(value) else float(value)


def normalize_games(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    game_rows: list[tuple] = []
    team_rows: dict[str, tuple] = {}
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        native_game_id = row.get("game_id")
        home, away, season, gameday, gametime = (
            row.get("home_team"), row.get("away_team"), row.get("season"),
            row.get("gameday"), row.get("gametime"),
        )

        if pd.isna(native_game_id) or pd.isna(home) or pd.isna(away) or pd.isna(season) or pd.isna(gameday):
            quarantined.append(QuarantinedRow("games", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue
        if pd.isna(gametime):
            quarantined.append(QuarantinedRow("games", LEAGUE, "missing_gametime_cannot_establish_precise_kickoff",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue
        commence_time = _nfl_kickoff_utc(str(gameday), str(gametime))
        if commence_time is None:
            quarantined.append(QuarantinedRow("games", LEAGUE, "unparseable_kickoff_timestamp",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue

        home_team_id, away_team_id = nfl_team_id(str(home)), nfl_team_id(str(away))
        team_rows.setdefault(home_team_id, (home_team_id, LEAGUE, str(home), str(home)))
        team_rows.setdefault(away_team_id, (away_team_id, LEAGUE, str(away), str(away)))

        week = None if pd.isna(row.get("week")) else int(row["week"])
        game_id = build_canonical_game_id(LEAGUE, int(season), week, home_team_id, away_team_id, commence_time)
        home_score = None if pd.isna(row.get("home_score")) else int(row["home_score"])
        away_score = None if pd.isna(row.get("away_score")) else int(row["away_score"])

        game_rows.append((
            game_id, LEAGUE, int(season), week, row.get("game_type"), commence_time,
            home_team_id, away_team_id, 0, row.get("location"),
            home_score, away_score, int(home_score is not None and away_score is not None),
            str(native_game_id), raw_source_file_id, utc_now(),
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
    df = pd.read_csv(raw_csv_path, low_memory=False)

    player_rows: dict[str, tuple] = {}
    roster_rows: list[tuple] = []
    team_rows: dict[str, tuple] = {}
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        gsis_id, team, season, full_name = row.get("gsis_id"), row.get("team"), row.get("season"), row.get("full_name")
        if pd.isna(gsis_id) or pd.isna(team) or pd.isna(season) or pd.isna(full_name):
            quarantined.append(QuarantinedRow("rosters", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue

        player_id = nfl_player_id(str(gsis_id))
        team_id = nfl_team_id(str(team))
        team_rows.setdefault(team_id, (team_id, LEAGUE, str(team), str(team)))
        player_rows[player_id] = (player_id, LEAGUE, str(full_name), row.get("position"), str(gsis_id),
                                   raw_source_file_id, utc_now())
        week = None if pd.isna(row.get("week")) else int(row["week"])
        roster_rows.append((new_id(), LEAGUE, player_id, team_id, int(season), week, row.get("status"),
                             row.get("jersey_number"), row.get("depth_chart_position"), raw_source_file_id, utc_now()))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executemany(
            "INSERT INTO teams (team_id, league_id, current_name, current_code) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(team_id) DO NOTHING",
            list(team_rows.values()),
        )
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


def normalize_plays(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    game_lookup = load_native_game_id_lookup(db_file, LEAGUE)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    rows_to_insert = []
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        native_game_id, play_id_native = row.get("game_id"), row.get("play_id")
        if pd.isna(native_game_id) or pd.isna(play_id_native):
            quarantined.append(QuarantinedRow("plays", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), {}))
            continue
        game_id = game_lookup.get(str(native_game_id))
        if game_id is None:
            quarantined.append(QuarantinedRow("plays", LEAGUE, "unresolved_game_id", raw_source_file_id, int(idx),
                                               {"native_game_id": str(native_game_id)}))
            continue

        posteam, defteam = row.get("posteam"), row.get("defteam")
        offense_team_id = nfl_team_id(str(posteam)) if pd.notna(posteam) else None
        defense_team_id = nfl_team_id(str(defteam)) if pd.notna(defteam) else None
        play_id = f"{game_id}::{int(play_id_native)}"

        interception, fumble_lost = row.get("interception"), row.get("fumble_lost")
        is_turnover = None
        if pd.notna(interception) or pd.notna(fumble_lost):
            is_turnover = int(bool(interception) or bool(fumble_lost))

        rows_to_insert.append((
            play_id, LEAGUE, game_id, offense_team_id, defense_team_id,
            None if pd.isna(row.get("qtr")) else int(row["qtr"]),
            None if pd.isna(row.get("down")) else int(row["down"]),
            None if pd.isna(row.get("ydstogo")) else int(row["ydstogo"]),
            None if pd.isna(row.get("yardline_100")) else int(row["yardline_100"]),
            row.get("play_type") if pd.notna(row.get("play_type")) else None,
            None if pd.isna(row.get("yards_gained")) else float(row["yards_gained"]),
            None if pd.isna(row.get("epa")) else float(row["epa"]),
            None if pd.isna(row.get("touchdown")) else int(row["touchdown"]),
            raw_source_file_id, str(int(play_id_native)), utc_now(), is_turnover,
        ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO plays (
                play_id, league_id, game_id, offense_team_id, defense_team_id,
                quarter, down, distance, yard_line, play_type, yards_gained,
                epa, is_scoring_play, raw_source_file_id, raw_row_ref, normalized_at, is_turnover
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(play_id) DO UPDATE SET is_turnover = excluded.is_turnover
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("plays", len(df), len(rows_to_insert), len(quarantined))


def normalize_player_game_stats(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    game_lookup = load_game_lookup(db_file, LEAGUE)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    rows_to_insert = []
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        season, week = row.get("season"), row.get("week")
        team, opponent, player_id_native = row.get("recent_team"), row.get("opponent_team"), row.get("player_id")
        if pd.isna(season) or pd.isna(week) or pd.isna(team) or pd.isna(opponent) or pd.isna(player_id_native):
            quarantined.append(QuarantinedRow("player_game_stats", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue

        team_id, opp_id = nfl_team_id(str(team)), nfl_team_id(str(opponent))
        key = (int(season), int(week), frozenset({team_id, opp_id}))
        game_id = game_lookup.get(key)
        if game_id is None:
            quarantined.append(QuarantinedRow("player_game_stats", LEAGUE, "unresolved_game", raw_source_file_id,
                                               int(idx), {"season": season, "week": week, "team": team, "opponent": opponent}))
            continue

        player_id = nfl_player_id(str(player_id_native))
        rows_to_insert.append((
            new_id(), LEAGUE, game_id, player_id, team_id,
            _num(row.get("passing_yards")), _num(row.get("rushing_yards")), _num(row.get("receiving_yards")),
            _num(row.get("passing_tds")), _num(row.get("rushing_tds")), _num(row.get("receiving_tds")),
            raw_source_file_id, utc_now(),
        ))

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


def normalize_snap_counts(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    game_lookup = load_native_game_id_lookup(db_file, LEAGUE)
    df = pd.read_csv(raw_csv_path, low_memory=False)

    rows_to_insert = []
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        native_game_id, player, team = row.get("game_id"), row.get("pfr_player_id"), row.get("team")
        if pd.isna(native_game_id) or pd.isna(player) or pd.isna(team):
            quarantined.append(QuarantinedRow("snap_counts", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue
        game_id = game_lookup.get(str(native_game_id))
        if game_id is None:
            quarantined.append(QuarantinedRow("snap_counts", LEAGUE, "unresolved_game_id", raw_source_file_id,
                                               int(idx), {"native_game_id": str(native_game_id)}))
            continue
        team_id = nfl_team_id(str(team))
        player_id = f"NFL-PFR-{player}"  # pfr_player_id namespace, distinct from gsis_id
        rows_to_insert.append((
            new_id(), LEAGUE, game_id, player_id, team_id,
            _num(row.get("offense_snaps")), _num(row.get("offense_pct")),
            _num(row.get("defense_snaps")), _num(row.get("defense_pct")),
            _num(row.get("st_snaps")), _num(row.get("st_pct")),
            raw_source_file_id, utc_now(),
        ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO snap_counts (
                snap_count_id, league_id, game_id, player_id, team_id,
                offense_snaps, offense_pct, defense_snaps, defense_pct, st_snaps, st_pct,
                raw_source_file_id, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id, player_id) DO NOTHING
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("snap_counts", len(df), len(rows_to_insert), len(quarantined))


def normalize_injuries(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    """known_at is approximated as the start of that (season, week) -- NFL
    injury reports have no exact publish date in this source, only weekly
    granularity. Always <= that week's games (fails toward excluding data,
    never toward leaking it) -- see docs/canonical_football_schema.md."""
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    week_start: dict[tuple[int, int], str] = {}
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row
        for r in conn.execute(
            "SELECT season, week, MIN(commence_time) AS earliest FROM games WHERE league_id = ? GROUP BY season, week",
            (LEAGUE,),
        ):
            week_start[(r["season"], r["week"])] = r["earliest"]

    df = pd.read_csv(raw_csv_path, low_memory=False)
    rows_to_insert = []
    team_rows: dict[str, tuple] = {}
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        gsis_id, team, season, week = row.get("gsis_id"), row.get("team"), row.get("season"), row.get("week")
        if pd.isna(gsis_id) or pd.isna(team) or pd.isna(season) or pd.isna(week):
            quarantined.append(QuarantinedRow("injuries", LEAGUE, "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue
        known_at = week_start.get((int(season), int(week)))
        if known_at is None:
            quarantined.append(QuarantinedRow("injuries", LEAGUE, "no_games_found_for_week_to_anchor_known_at",
                                               raw_source_file_id, int(idx), {"season": season, "week": week}))
            continue
        player_id = nfl_player_id(str(gsis_id))
        team_id = nfl_team_id(str(team))
        team_rows.setdefault(team_id, (team_id, LEAGUE, str(team), str(team)))
        rows_to_insert.append((
            new_id(), LEAGUE, player_id, team_id, int(season), int(week), row.get("game_type"),
            row.get("report_status"), row.get("practice_status"), known_at,
            "start_of_week (earliest kickoff among that week's games) -- no exact report date in source",
            raw_source_file_id, utc_now(),
        ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            "INSERT INTO teams (team_id, league_id, current_name, current_code) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(team_id) DO NOTHING",
            list(team_rows.values()),
        )
        conn.executemany(
            """
            INSERT INTO injuries (
                injury_report_id, league_id, player_id, team_id, season, week, game_type,
                report_status, practice_status, known_at, known_at_is_approximated,
                approximation_method, raw_source_file_id, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            ON CONFLICT(player_id, season, week, game_type) DO NOTHING
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("injuries", len(df), len(rows_to_insert), len(quarantined))


def normalize_depth_charts(db_file: str, raw_csv_path: str) -> NormalizeSummary:
    """nflverse depth_charts has two source schemas, confirmed by directly
    reading both raw files:
      - ESPN-sourced (2025+): has an exact per-snapshot `dt` timestamp --
        used as-is, known_at_is_approximated=0.
      - Legacy NFL Data Exchange (2016-2024, confirmed via column diff --
        club_code/depth_position/depth_team/formation/season/week, no `dt`):
        only (season, week) granularity, so known_at is approximated as the
        start of that week (earliest kickoff among that week's games) --
        same conservative, documented approach as normalize_injuries, and
        the same known_at_is_approximated=1 flag."""
    raw_source_file_id = register_raw_source_file(db_file, raw_csv_path)
    df = pd.read_csv(raw_csv_path, low_memory=False)
    is_legacy = "dt" not in df.columns

    week_start: dict[tuple[int, int], str] = {}
    if is_legacy:
        with closing(sqlite3.connect(db_file)) as conn:
            conn.row_factory = sqlite3.Row
            for r in conn.execute(
                "SELECT season, week, MIN(commence_time) AS earliest FROM games WHERE league_id = ? GROUP BY season, week",
                (LEAGUE,),
            ):
                week_start[(r["season"], r["week"])] = r["earliest"]

    rows_to_insert = []
    team_rows: dict[str, tuple] = {}
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        if is_legacy:
            team, season, week = row.get("club_code"), row.get("season"), row.get("week")
            gsis_id = row.get("gsis_id")
            if pd.isna(team) or pd.isna(season) or pd.isna(week):
                quarantined.append(QuarantinedRow("depth_charts", LEAGUE, "missing_required_field",
                                                   raw_source_file_id, int(idx), row.to_dict()))
                continue
            known_at = week_start.get((int(season), int(week)))
            if known_at is None:
                quarantined.append(QuarantinedRow("depth_charts", LEAGUE, "no_games_found_for_week_to_anchor_known_at",
                                                   raw_source_file_id, int(idx), {"season": season, "week": week}))
                continue
            team_id = nfl_team_id(str(team))
            team_rows.setdefault(team_id, (team_id, LEAGUE, str(team), str(team)))
            player_id = nfl_player_id(str(gsis_id)) if pd.notna(gsis_id) else None
            rows_to_insert.append((
                new_id(), LEAGUE, team_id, player_id, row.get("formation"), row.get("depth_position"),
                None if pd.isna(row.get("depth_team")) else int(row["depth_team"]),
                known_at, 1, raw_source_file_id, utc_now(),
            ))
        else:
            team, dt, gsis_id = row.get("team"), row.get("dt"), row.get("gsis_id")
            if pd.isna(team) or pd.isna(dt):
                quarantined.append(QuarantinedRow("depth_charts", LEAGUE, "missing_required_field",
                                                   raw_source_file_id, int(idx), row.to_dict()))
                continue
            team_id = nfl_team_id(str(team))
            team_rows.setdefault(team_id, (team_id, LEAGUE, str(team), str(team)))
            player_id = nfl_player_id(str(gsis_id)) if pd.notna(gsis_id) else None
            rows_to_insert.append((
                new_id(), LEAGUE, team_id, player_id, row.get("pos_grp"), row.get("pos_slot"),
                None if pd.isna(row.get("pos_rank")) else int(row["pos_rank"]),
                str(dt), 0, raw_source_file_id, utc_now(),
            ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            "INSERT INTO teams (team_id, league_id, current_name, current_code) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(team_id) DO NOTHING",
            list(team_rows.values()),
        )
        conn.executemany(
            """
            INSERT INTO depth_charts (
                depth_chart_entry_id, league_id, team_id, player_id,
                position_group, position_slot, depth_rank, known_at, known_at_is_approximated,
                raw_source_file_id, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(team_id, player_id, position_slot, known_at) DO NOTHING
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("depth_charts", len(df), len(rows_to_insert), len(quarantined))


def derive_team_game_stats(db_file: str) -> NormalizeSummary:
    return _shared_derive_team_game_stats(db_file, LEAGUE)
