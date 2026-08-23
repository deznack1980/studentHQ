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
