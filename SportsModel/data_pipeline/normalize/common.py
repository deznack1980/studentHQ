from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone

from .quarantine import QuarantinedRow, quarantine_row


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass
class NormalizeSummary:
    entity: str
    rows_read: int
    rows_normalized: int
    rows_quarantined: int


def load_game_lookup(db_file: str, league: str) -> dict[tuple[int, object, frozenset], str]:
    """(season, week, {home_team_id, away_team_id}) -> canonical game_id.

    Several raw sources (nflverse player_stats/snap_counts/injuries) don't
    carry a game_id matching the schedules file directly -- they identify a
    game only by season+week+team(s). This is how those get resolved back to
    the canonical game_id normalize_games already assigned, instead of
    minting a second, inconsistent identity for the same game.
    """
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT game_id, season, week, home_team_id, away_team_id FROM games WHERE league_id = ?",
            (league,),
        ).fetchall()
    lookup: dict[tuple[int, object, frozenset], str] = {}
    for r in rows:
        key = (r["season"], r["week"], frozenset({r["home_team_id"], r["away_team_id"]}))
        lookup[key] = r["game_id"]
    return lookup


def load_native_game_id_lookup(db_file: str, league: str) -> dict[str, str]:
    """source_native_game_id -> canonical game_id, for sources whose raw
    game_id already matches the schedules file's native id directly (e.g.
    nflverse PBP's game_id matches nflverse schedules' game_id)."""
    with closing(sqlite3.connect(db_file)) as conn:
        rows = conn.execute(
            "SELECT source_native_game_id, game_id FROM games WHERE league_id = ? AND source_native_game_id IS NOT NULL",
            (league,),
        ).fetchall()
    return {native: canonical for native, canonical in rows}


def quarantine(db_file: str, *, entity: str, league: str, reason: str,
                raw_source_file_id: str, row_index: int, row_payload: dict) -> None:
    quarantine_row(
        db_file,
        QuarantinedRow(
            entity=entity, league=league, reason=reason,
            raw_source_file_id=raw_source_file_id, row_index=row_index, row_payload=row_payload,
        ),
    )


def derive_team_game_stats(db_file: str, league: str) -> NormalizeSummary:
    """Derived from already-normalized `plays` -- never raw-ingested (no
    per-team-per-game stat file exists from any confirmed source for either
    league). Shared between nfl.py/ncaaf.py since the aggregation is
    league-agnostic once `plays`/`games` are populated.

    explosive_play_rate threshold: yards_gained >= 15 on any play type (a
    single, documented, league-agnostic definition -- not tuned per team).
    success_rate: epa > 0 (the field's own true EPA, not a fabricated proxy).
    """
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row
        offense_rows = conn.execute(
            """
            SELECT g.game_id, g.home_team_id, g.away_team_id, p.offense_team_id,
                   COUNT(*) n, SUM(p.yards_gained) total_yards, AVG(p.epa) epa_per_play,
                   SUM(COALESCE(p.is_turnover, 0)) turnovers,
                   CAST(SUM(CASE WHEN p.epa > 0 THEN 1 ELSE 0 END) AS REAL)
                       / NULLIF(SUM(CASE WHEN p.epa IS NOT NULL THEN 1 ELSE 0 END), 0) AS success_rate,
                   CAST(SUM(CASE WHEN p.yards_gained >= 15 THEN 1 ELSE 0 END) AS REAL)
                       / NULLIF(SUM(CASE WHEN p.yards_gained IS NOT NULL THEN 1 ELSE 0 END), 0) AS explosive_play_rate,
                   CAST(SUM(CASE WHEN p.down = 3 AND p.yards_gained >= p.distance THEN 1 ELSE 0 END) AS REAL)
                       / NULLIF(SUM(CASE WHEN p.down = 3 THEN 1 ELSE 0 END), 0) AS third_down_conversion_rate
            FROM games g JOIN plays p ON p.game_id = g.game_id
            WHERE g.league_id = ? AND p.offense_team_id IS NOT NULL
            GROUP BY g.game_id, p.offense_team_id
            """,
            (league,),
        ).fetchall()
        turnovers_forced = {
            (r["game_id"], r["defense_team_id"]): r["turnovers_forced"]
            for r in conn.execute(
                """
                SELECT p.game_id, p.defense_team_id, SUM(COALESCE(p.is_turnover, 0)) turnovers_forced
                FROM plays p JOIN games g ON g.game_id = p.game_id
                WHERE g.league_id = ? AND p.defense_team_id IS NOT NULL
                GROUP BY p.game_id, p.defense_team_id
                """,
                (league,),
            ).fetchall()
        }
        rows_to_insert = [
            (
                new_id(), league, r["game_id"], r["offense_team_id"],
                int(r["offense_team_id"] == r["home_team_id"]),
                r["n"], r["total_yards"], r["epa_per_play"], "plays", utc_now(),
                r["turnovers"], turnovers_forced.get((r["game_id"], r["offense_team_id"])),
                r["success_rate"], r["explosive_play_rate"], r["third_down_conversion_rate"],
            )
            for r in offense_rows
        ]
        with conn:
            conn.executemany(
                """
                INSERT INTO team_game_stats (
                    team_game_stat_id, league_id, game_id, team_id, is_home,
                    total_plays, total_yards, epa_per_play, derived_from, computed_at,
                    turnovers, turnovers_forced, success_rate, explosive_play_rate, third_down_conversion_rate
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, team_id) DO UPDATE SET
                    total_plays=excluded.total_plays, total_yards=excluded.total_yards,
                    epa_per_play=excluded.epa_per_play, computed_at=excluded.computed_at,
                    turnovers=excluded.turnovers, turnovers_forced=excluded.turnovers_forced,
                    success_rate=excluded.success_rate, explosive_play_rate=excluded.explosive_play_rate,
                    third_down_conversion_rate=excluded.third_down_conversion_rate
                """,
                rows_to_insert,
            )
    return NormalizeSummary("team_game_stats", len(offense_rows), len(rows_to_insert), 0)
