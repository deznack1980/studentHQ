from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from typing import Any

from .point_in_time import is_strictly_before_cutoff, is_visible_before_cutoff

# Historical/postgame entities: eligible only from a STRICTLY earlier source
# game (never the target game itself, never a future game). Deliberately
# lightweight -- these reference *which prior games* have data in each
# entity, not the full row payloads, so this stays a data-availability
# reconstruction tool and not a feature-computation pipeline (feature
# selection/computation is explicitly out of scope for this phase).
HISTORICAL_ENTITIES = ("team_game_stats", "player_game_stats", "plays", "snap_counts")

# Pregame entities: eligible when their own known_at/published_at is at or
# before the cutoff (inclusive). Small enough per team to materialize the
# actual records, which is what makes them usable as pregame facts at all.
PREGAME_ENTITIES = ("injuries", "depth_charts", "rankings")


@dataclass(frozen=True)
class EligibleFact:
    entity: str
    eligibility_class: str  # "pregame" | "historical"
    team_id: str
    known_at: str  # the timestamp that made this fact knowable (or source game's commence_time)
    raw_source_file_id: str
    record_id: str | None = None       # primary key of the source row, for pregame facts
    game_id: str | None = None         # source game, for historical facts
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PregameSnapshot:
    league: str
    target_game_id: str
    data_cutoff_at: str
    home_team_id: str
    away_team_id: str
    pregame_facts: list[EligibleFact]
    historical_facts: list[EligibleFact]
    excluded_entities: list[str]  # documented gaps, e.g. "rosters:NCAAF (no known_at source)"


class UnknownGameError(ValueError):
    pass


def _fetch_target_game(conn: sqlite3.Connection, league: str, target_game_id: str) -> sqlite3.Row:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM games WHERE game_id = ? AND league_id = ?", (target_game_id, league),
    ).fetchone()
    if row is None:
        raise UnknownGameError(f"No game {target_game_id!r} in league {league!r}")
    return row


def _historical_facts_for_team(
    conn: sqlite3.Connection, entity: str, league: str, team_id: str, data_cutoff_at: str,
) -> list[EligibleFact]:
    """Which prior games (strictly earlier commence_time) have `entity` data
    for this team -- gated through point_in_time.is_strictly_before_cutoff,
    never a raw SQL '<' comparison alone, so the eligibility decision always
    funnels through the one reviewed function."""
    team_column = {
        "team_game_stats": "team_id", "player_game_stats": "team_id",
        "plays": "offense_team_id", "snap_counts": "team_id",
    }[entity]
    # team_game_stats is DERIVED from plays (no raw_source_file_id of its own --
    # see docs/canonical_football_schema.md); its lineage is `derived_from`
    # instead. Every other historical entity is raw-ingested.
    lineage_expr = "e.derived_from" if entity == "team_game_stats" else "e.raw_source_file_id"
    rows = conn.execute(
        f"""
        SELECT DISTINCT e.game_id, g.commence_time, {lineage_expr} AS lineage_ref
        FROM {entity} e JOIN games g ON g.game_id = e.game_id
        WHERE e.{team_column} = ? AND g.league_id = ?
        """,
        (team_id, league),
    ).fetchall()
    facts = []
    for r in rows:
        try:
            eligible = is_strictly_before_cutoff(r["commence_time"], data_cutoff_at)
        except ValueError:
            continue  # unusable timestamp comparison fails closed -- excluded, not crashed
        if eligible:
            facts.append(EligibleFact(
                entity=entity, eligibility_class="historical", team_id=team_id,
                known_at=r["commence_time"], raw_source_file_id=r["lineage_ref"],
                game_id=r["game_id"],
            ))
    return facts


def _pregame_facts_for_team(
    conn: sqlite3.Connection, entity: str, league: str, team_id: str, data_cutoff_at: str,
) -> list[EligibleFact]:
    """Actual eligible records for a pregame entity -- small enough per team
    to materialize, gated through point_in_time.is_visible_before_cutoff."""
    id_column, known_at_column = {
        "injuries": ("injury_report_id", "known_at"),
        "depth_charts": ("depth_chart_entry_id", "known_at"),
        "rankings": ("ranking_id", "published_at"),
    }[entity]
    rows = conn.execute(
        f"SELECT * FROM {entity} WHERE team_id = ? AND league_id = ?", (team_id, league),
    ).fetchall()
    facts = []
    for r in rows:
        known_at = r[known_at_column]
        if known_at is None:
            continue  # missing knowability fails closed -- never included
        try:
            eligible = is_visible_before_cutoff(known_at, data_cutoff_at)
        except ValueError:
            continue  # ambiguous/unusable timestamp fails closed -- excluded, not crashed
        if eligible:
            facts.append(EligibleFact(
                entity=entity, eligibility_class="pregame", team_id=team_id,
                known_at=known_at, raw_source_file_id=r["raw_source_file_id"],
                record_id=str(r[id_column]), payload=dict(r),
            ))
    return facts


def build_pregame_snapshot(
    db_file: str, *, league: str, target_game_id: str, data_cutoff_at: str | None = None,
) -> PregameSnapshot:
    """Reconstruct only the information actually knowable by `data_cutoff_at`
    for `target_game_id`. Defaults `data_cutoff_at` to the target game's own
    commence_time (the standard "pregame" case) when not given explicitly.

    Read-only: never writes to data/raw or the normalized tables it reads
    from -- only ever queries them.
    """
    with closing(sqlite3.connect(db_file)) as conn:
        target = _fetch_target_game(conn, league, target_game_id)
        cutoff = data_cutoff_at or target["commence_time"]

        pregame_facts: list[EligibleFact] = []
        historical_facts: list[EligibleFact] = []
        excluded_entities: list[str] = []

        for team_id in (target["home_team_id"], target["away_team_id"]):
            for entity in HISTORICAL_ENTITIES:
                historical_facts.extend(_historical_facts_for_team(conn, entity, league, team_id, cutoff))
            for entity in PREGAME_ENTITIES:
                pregame_facts.extend(_pregame_facts_for_team(conn, entity, league, team_id, cutoff))

        # Rosters: NFL has real per-week granularity (confirmed against the
        # ingested data) that can anchor a known_at via that week's earliest
        # kickoff, the same approximation technique used for injuries. NCAAF
        # rosters are season-level only with no per-week signal, so there is
        # no defensible known_at to compute -- excluded rather than guessed.
        if league == "NFL":
            pregame_facts.extend(_nfl_roster_facts(conn, target["home_team_id"], cutoff))
            pregame_facts.extend(_nfl_roster_facts(conn, target["away_team_id"], cutoff))
        else:
            excluded_entities.append(
                f"rosters:{league} (season-level only, no per-week known_at source to anchor point-in-time eligibility)"
            )

        return PregameSnapshot(
            league=league, target_game_id=target_game_id, data_cutoff_at=cutoff,
            home_team_id=target["home_team_id"], away_team_id=target["away_team_id"],
            pregame_facts=pregame_facts, historical_facts=historical_facts,
            excluded_entities=excluded_entities,
        )


def _nfl_roster_facts(conn: sqlite3.Connection, team_id: str, data_cutoff_at: str) -> list[EligibleFact]:
    rows = conn.execute(
        "SELECT * FROM rosters WHERE team_id = ? AND league_id = 'NFL' AND week IS NOT NULL", (team_id,),
    ).fetchall()
    if not rows:
        return []
    week_start = _nfl_week_start_lookup(conn)
    facts = []
    for r in rows:
        known_at = week_start.get((r["season"], r["week"]))
        if known_at is None:
            continue  # can't anchor this row's week to a known kickoff -- fails closed
        try:
            eligible = is_visible_before_cutoff(known_at, data_cutoff_at)
        except ValueError:
            continue  # ambiguous/unusable timestamp fails closed -- excluded, not crashed
        if eligible:
            facts.append(EligibleFact(
                entity="rosters", eligibility_class="pregame", team_id=team_id,
                known_at=known_at, raw_source_file_id=r["raw_source_file_id"],
                record_id=str(r["roster_entry_id"]), payload=dict(r),
            ))
    return facts


def _nfl_week_start_lookup(conn: sqlite3.Connection) -> dict[tuple[int, int], str]:
    lookup: dict[tuple[int, int], str] = {}
    for r in conn.execute(
        "SELECT season, week, MIN(commence_time) AS earliest FROM games WHERE league_id = 'NFL' GROUP BY season, week"
    ):
        lookup[(r[0], r[1])] = r[2]
    return lookup
