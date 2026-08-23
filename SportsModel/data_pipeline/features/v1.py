from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..point_in_time import is_strictly_before_cutoff, is_visible_before_cutoff

"""SportsModel Football Feature Set v1 (Priority: NFL/NCAAF).

Every feature is computed from the canonical normalized layer only, gated
through point_in_time.py -- the same primitives pregame_builder.py itself
uses. No sportsbook odds/spreads/totals/results/settlement data enters any
computation here (the normalized schema doesn't even carry those columns
for `games`/`team_game_stats`/etc. -- there is nothing to accidentally use).

MISSING_REASONS is the closed vocabulary requested by the phase spec:
"not applicable" (wrong league for this feature), "source unavailable"
(the underlying data was never ingested for this team/season),
"insufficient prior games" (not enough history yet, e.g. week 1), and
"unknown" (a genuine computation failure -- reserved, should not occur
in practice; used only as an explicit fallback so nothing crashes silently).

Every ComputedFeature also carries the exact source_known_at/eligibility_class
that justifies it, so the feature-store writer (feature_store.py) can
independently re-verify point-in-time eligibility at write time instead of
trusting this module's arithmetic blindly -- a present feature value's
source_known_at is the most recent contributing fact's own timestamp (never
a fabricated one); a missing feature's source_known_at is the cutoff itself
("we know at prediction time that this data is unavailable" is a trivially
pregame-safe fact).
"""

NOT_APPLICABLE = "not_applicable"
SOURCE_UNAVAILABLE = "source_unavailable"
INSUFFICIENT_PRIOR_GAMES = "insufficient_prior_games"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class ComputedFeature:
    name: str
    value: Any
    source_entity: str
    eligibility_class: str  # "pregame" | "historical"
    source_known_at: str
    missing_reason: str | None = None  # None means value is present and usable


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _missing(name: str, source_entity: str, data_cutoff_at: str, reason: str) -> ComputedFeature:
    return ComputedFeature(name, None, source_entity, "pregame", data_cutoff_at, reason)


def _prior_games(conn: sqlite3.Connection, league: str, team_id: str, season: int, data_cutoff_at: str) -> list[sqlite3.Row]:
    """Team's own games this season, strictly before the cutoff, most recent
    first -- gated through point_in_time.is_strictly_before_cutoff, the same
    primitive pregame_builder.py uses for every historical entity."""
    rows = conn.execute(
        "SELECT * FROM games WHERE league_id = ? AND season = ? AND (home_team_id = ? OR away_team_id = ?)",
        (league, season, team_id, team_id),
    ).fetchall()
    eligible = [r for r in rows if is_strictly_before_cutoff(r["commence_time"], data_cutoff_at)]
    eligible.sort(key=lambda r: r["commence_time"], reverse=True)
    return eligible


def _team_result(row: sqlite3.Row, team_id: str) -> tuple[float, float, float]:
    if row["home_team_id"] == team_id:
        own, opp = row["home_score"], row["away_score"]
    else:
        own, opp = row["away_score"], row["home_score"]
    if own is None or opp is None:
        return (None, None, None)
    win_value = 1.0 if own > opp else 0.0 if own < opp else 0.5
    return (float(own), float(opp), win_value)


def _rolling_window_features(
    prior: list[sqlite3.Row], team_id: str, window: int, data_cutoff_at: str,
) -> dict[str, ComputedFeature]:
    names = (f"rolling_win_rate_{window}", f"rolling_point_diff_{window}",
             f"rolling_points_scored_{window}", f"rolling_points_allowed_{window}")
    usable = [g for g in prior[:window] if g["home_score"] is not None and g["away_score"] is not None]
    if len(prior) < window or len(usable) < window:
        return {n: _missing(n, "games", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES) for n in names}

    results = [_team_result(g, team_id) for g in usable]
    own_scores, opp_scores, wins = zip(*results)
    most_recent_known_at = usable[0]["commence_time"]  # usable is DESC-sorted -- [0] is the latest contributor
    kwargs = dict(source_entity="games", eligibility_class="historical", source_known_at=most_recent_known_at)
    return {
        names[0]: ComputedFeature(names[0], sum(wins) / len(wins), **kwargs),
        names[1]: ComputedFeature(names[1], sum(o - a for o, a in zip(own_scores, opp_scores)) / len(results), **kwargs),
        names[2]: ComputedFeature(names[2], sum(own_scores) / len(own_scores), **kwargs),
        names[3]: ComputedFeature(names[3], sum(opp_scores) / len(opp_scores), **kwargs),
    }


def _rest_days(prior: list[sqlite3.Row], data_cutoff_at: str) -> tuple[ComputedFeature, ComputedFeature]:
    if not prior:
        return (
            _missing("rest_days", "games", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES),
            _missing("short_rest_indicator", "games", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES),
        )
    known_at = prior[0]["commence_time"]
    days = (_parse(data_cutoff_at) - _parse(known_at)).total_seconds() / 86400.0
    return (
        ComputedFeature("rest_days", days, "games", "historical", known_at),
        ComputedFeature("short_rest_indicator", bool(days < 6), "games", "historical", known_at),
    )


def _core_team_form(conn: sqlite3.Connection, league: str, team_id: str, season: int, data_cutoff_at: str) -> list[ComputedFeature]:
    prior = _prior_games(conn, league, team_id, season, data_cutoff_at)
    games_played_known_at = prior[0]["commence_time"] if prior else data_cutoff_at
    games_played_class = "historical" if prior else "pregame"
    features = [ComputedFeature("games_played_prior", len(prior), "games", games_played_class, games_played_known_at)]
    for window in (3, 5, 10):
        features.extend(_rolling_window_features(prior, team_id, window, data_cutoff_at).values())
    rest_days, short_rest = _rest_days(prior, data_cutoff_at)
    features.extend([rest_days, short_rest])
    return features


def _efficiency_features(conn: sqlite3.Connection, league: str, team_id: str, season: int, data_cutoff_at: str) -> list[ComputedFeature]:
    rows = conn.execute(
        """
        SELECT tgs.*, g.commence_time AS game_commence_time FROM team_game_stats tgs
        JOIN games g ON g.game_id = tgs.game_id
        WHERE tgs.team_id = ? AND g.league_id = ? AND g.season = ?
        """,
        (team_id, league, season),
    ).fetchall()
    eligible = [r for r in rows if is_strictly_before_cutoff(r["game_commence_time"], data_cutoff_at)]

    names = (
        "off_yards_per_play_season", "off_epa_per_play_season", "success_rate_season",
        "explosive_play_rate_season", "third_down_conversion_rate_season",
        "plays_per_game_season", "turnover_margin_season",
    )
    if not eligible:
        return [_missing(n, "team_game_stats", data_cutoff_at, SOURCE_UNAVAILABLE) for n in names]

    known_at = max(r["game_commence_time"] for r in eligible)
    kwargs = dict(source_entity="team_game_stats", eligibility_class="historical", source_known_at=known_at)

    def _avg(col: str) -> float | None:
        values = [r[col] for r in eligible if r[col] is not None]
        return (sum(values) / len(values)) if values else None

    total_yards = [r["total_yards"] for r in eligible if r["total_yards"] is not None and r["total_plays"]]
    total_plays = [r["total_plays"] for r in eligible if r["total_yards"] is not None and r["total_plays"]]
    off_ypp = (sum(total_yards) / sum(total_plays)) if total_plays and sum(total_plays) else None

    margins = [
        r["turnovers_forced"] - r["turnovers"]
        for r in eligible if r["turnovers_forced"] is not None and r["turnovers"] is not None
    ]
    turnover_margin = (sum(margins) / len(margins)) if margins else None

    def _feat(name: str, value) -> ComputedFeature:
        return ComputedFeature(name, value, missing_reason=None if value is not None else SOURCE_UNAVAILABLE, **kwargs)

    return [
        _feat("off_yards_per_play_season", off_ypp),
        _feat("off_epa_per_play_season", _avg("epa_per_play")),
        _feat("success_rate_season", _avg("success_rate")),
        _feat("explosive_play_rate_season", _avg("explosive_play_rate")),
        _feat("third_down_conversion_rate_season", _avg("third_down_conversion_rate")),
        _feat("plays_per_game_season", _avg("total_plays")),
        _feat("turnover_margin_season", turnover_margin),
    ]


def _eligible_pregame_rows(
    conn: sqlite3.Connection, entity: str, league: str, team_id: str, known_at_column: str, data_cutoff_at: str,
) -> list[sqlite3.Row]:
    """Same point-in-time contract as pregame_builder._pregame_facts_for_team
    (is_visible_before_cutoff, fails closed on null/ambiguous known_at), but
    scoped to exactly one team/entity -- pregame_builder computes both teams
    and all historical entities every call, which is unnecessary overhead
    when a feature only needs one team's injuries, say."""
    rows = conn.execute(f"SELECT * FROM {entity} WHERE team_id = ? AND league_id = ?", (team_id, league)).fetchall()
    eligible = []
    for r in rows:
        known_at = r[known_at_column]
        if known_at is None:
            continue
        try:
            if is_visible_before_cutoff(known_at, data_cutoff_at):
                eligible.append(r)
        except ValueError:
            continue
    return eligible


def _personnel_features(
    conn: sqlite3.Connection, league: str, team_id: str, data_cutoff_at: str,
) -> list[ComputedFeature]:
    names_entities = (
        ("injury_burden_count", "injuries"), ("depth_chart_player_count", "depth_charts"),
        ("roster_continuity_rate", "rosters"), ("snap_share_avg_prior_game", "snap_counts"),
    )
    if league != "NFL":
        return [_missing(n, e, data_cutoff_at, NOT_APPLICABLE) for n, e in names_entities]

    injury_statuses = {"Out", "Doubtful", "Questionable"}
    injuries = _eligible_pregame_rows(conn, "injuries", league, team_id, "known_at", data_cutoff_at)
    # injuries accumulates one record per (player, week) across the whole
    # season -- the current burden is each player's MOST RECENT eligible
    # report, not every historical report ever filed for them.
    latest_per_player: dict[str, sqlite3.Row] = {}
    for r in injuries:
        existing = latest_per_player.get(r["player_id"])
        if existing is None or r["known_at"] > existing["known_at"]:
            latest_per_player[r["player_id"]] = r
    current_reports = list(latest_per_player.values())
    injury_burden = sum(1 for r in current_reports if r["report_status"] in injury_statuses)
    injury_known_at = max((r["known_at"] for r in current_reports), default=data_cutoff_at)
    # BUG FIX (found via the feature-store writer's own leakage guard rejecting
    # 1,524 rows in the first full NFL run): injuries are selected via
    # _eligible_pregame_rows, which gates on is_visible_before_cutoff (inclusive
    # <=) -- always a "pregame" fact, never "historical" (strict <). The
    # previous conditional mislabeled it "historical" whenever any report
    # existed, which the writer correctly rejected for the boundary case
    # known_at == data_cutoff_at (a week's very first game, whose injury
    # known_at approximation equals its own commence_time). No leakage
    # occurred -- the guard did exactly its job -- but real, otherwise-valid
    # rows were dropped and needed regenerating after this fix.
    injury_feature = ComputedFeature("injury_burden_count", injury_burden, "injuries", "pregame", injury_known_at)

    depth_chart = _eligible_pregame_rows(conn, "depth_charts", league, team_id, "known_at", data_cutoff_at)
    if depth_chart:
        latest_known_at = max(r["known_at"] for r in depth_chart)
        depth_chart_count = len({r["depth_chart_entry_id"] for r in depth_chart if r["known_at"] == latest_known_at})
        depth_chart_feature = ComputedFeature("depth_chart_player_count", depth_chart_count, "depth_charts", "pregame", latest_known_at)
    else:
        depth_chart_feature = _missing("depth_chart_player_count", "depth_charts", data_cutoff_at, SOURCE_UNAVAILABLE)

    # rosters have no own known_at column (see docs/canonical_football_schema.md) --
    # the real point-in-time gate, same as pregame_builder._nfl_roster_facts, is
    # each row's (season, week) mapped to that week's earliest kickoff.
    week_start: dict[tuple[int, int], str] = {
        (r["season"], r["week"]): r["earliest"]
        for r in conn.execute(
            "SELECT season, week, MIN(commence_time) AS earliest FROM games WHERE league_id = 'NFL' GROUP BY season, week"
        )
    }
    all_roster_rows = conn.execute(
        "SELECT * FROM rosters WHERE team_id = ? AND league_id = ? AND week IS NOT NULL", (team_id, league),
    ).fetchall()
    rosters = []
    for r in all_roster_rows:
        known_at = week_start.get((r["season"], r["week"]))
        if known_at is None:
            continue
        try:
            if is_visible_before_cutoff(known_at, data_cutoff_at):
                rosters.append(r)
        except ValueError:
            continue
    weeks = sorted({r["week"] for r in rosters if r["week"] is not None})
    if len(weeks) >= 2:
        latest_week, prior_week = weeks[-1], weeks[-2]
        latest_players = {r["player_id"] for r in rosters if r["week"] == latest_week}
        prior_players = {r["player_id"] for r in rosters if r["week"] == prior_week}
        continuity = len(latest_players & prior_players) / len(latest_players) if latest_players else None
        continuity_feature = ComputedFeature(
            "roster_continuity_rate", continuity, "rosters", "pregame", data_cutoff_at,
            missing_reason=None if continuity is not None else UNKNOWN,
        )
    else:
        continuity_feature = _missing("roster_continuity_rate", "rosters", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES)

    # NOTE: candidate games are fetched broadly, then is_strictly_before_cutoff
    # is the sole authority on eligibility (not the SQL comparison below) --
    # same discipline as every other lookup in this module, so a naive/
    # malformed commence_time value would be excluded, not silently mis-sorted.
    candidate_games = conn.execute(
        "SELECT game_id, commence_time FROM games WHERE league_id = 'NFL' AND (home_team_id = ? OR away_team_id = ?)",
        (team_id, team_id),
    ).fetchall()
    eligible_prior_games = sorted(
        (g for g in candidate_games if is_strictly_before_cutoff(g["commence_time"], data_cutoff_at)),
        key=lambda g: g["commence_time"], reverse=True,
    )
    prior_game_row = eligible_prior_games[0] if eligible_prior_games else None
    if prior_game_row:
        snap_rows = conn.execute(
            "SELECT offense_pct FROM snap_counts WHERE team_id = ? AND game_id = ? AND offense_pct IS NOT NULL",
            (team_id, prior_game_row[0]),
        ).fetchall()
        snap_share = (sum(r[0] for r in snap_rows) / len(snap_rows)) if snap_rows else None
        snap_feature = ComputedFeature(
            "snap_share_avg_prior_game", snap_share, "snap_counts", "historical", prior_game_row[1],
            missing_reason=None if snap_share is not None else SOURCE_UNAVAILABLE,
        )
    else:
        snap_feature = _missing("snap_share_avg_prior_game", "snap_counts", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES)

    return [injury_feature, depth_chart_feature, continuity_feature, snap_feature]


def _opponent_and_schedule_features(
    conn: sqlite3.Connection, league: str, team_id: str, opponent_team_id: str, season: int, data_cutoff_at: str,
) -> list[ComputedFeature]:
    opp_prior = _prior_games(conn, league, opponent_team_id, season, data_cutoff_at)
    opp_win_rate = _rolling_window_features(opp_prior, opponent_team_id, 5, data_cutoff_at)["rolling_win_rate_5"]
    opponent_feature = ComputedFeature(
        "opponent_rolling_win_rate_5", opp_win_rate.value, "games", opp_win_rate.eligibility_class,
        opp_win_rate.source_known_at, opp_win_rate.missing_reason,
    )

    team_prior = _prior_games(conn, league, team_id, season, data_cutoff_at)
    if not team_prior:
        sos_feature = _missing("strength_of_schedule_proxy", "games", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES)
    else:
        opponent_strengths = []
        for g in team_prior:
            past_opponent_id = g["away_team_id"] if g["home_team_id"] == team_id else g["home_team_id"]
            past_opponent_prior = _prior_games(conn, league, past_opponent_id, season, g["commence_time"])
            past_window = _rolling_window_features(past_opponent_prior, past_opponent_id, 5, g["commence_time"])
            if past_window["rolling_win_rate_5"].value is not None:
                opponent_strengths.append(past_window["rolling_win_rate_5"].value)
        known_at = team_prior[0]["commence_time"]
        sos_feature = ComputedFeature(
            "strength_of_schedule_proxy", (sum(opponent_strengths) / len(opponent_strengths)) if opponent_strengths else None,
            "games", "historical", known_at, None if opponent_strengths else SOURCE_UNAVAILABLE,
        )

    team_rest, _ = _rest_days(team_prior, data_cutoff_at)
    opp_rest, _ = _rest_days(opp_prior, data_cutoff_at)
    if team_rest.value is not None and opp_rest.value is not None:
        known_at = max(team_rest.source_known_at, opp_rest.source_known_at)
        diff_feature = ComputedFeature("rest_days_differential", team_rest.value - opp_rest.value, "games", "historical", known_at)
    else:
        diff_feature = _missing("rest_days_differential", "games", data_cutoff_at, INSUFFICIENT_PRIOR_GAMES)

    return [opponent_feature, sos_feature, diff_feature]


def compute_features_for_team(
    db_file: str, *, league: str, target_game_id: str, target_team_id: str, opponent_team_id: str,
    season: int, data_cutoff_at: str,
) -> list[ComputedFeature]:
    """All v1 features for one (target_game_id, target_team_id) row.
    Read-only: never mutates data/raw or the normalized tables it reads.
    """
    with closing(sqlite3.connect(db_file, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        is_home_row = conn.execute("SELECT home_team_id FROM games WHERE game_id = ?", (target_game_id,)).fetchone()
        is_home = ComputedFeature(
            "is_home", bool(is_home_row and is_home_row[0] == target_team_id), "games", "pregame", data_cutoff_at,
        )

        features = [is_home]
        features.extend(_core_team_form(conn, league, target_team_id, season, data_cutoff_at))
        features.extend(_efficiency_features(conn, league, target_team_id, season, data_cutoff_at))
        # _personnel_features already returns explicit not_applicable rows for
        # non-NFL leagues -- every registry feature_name is always represented
        # by exactly one ComputedFeature, present or missing, never silently
        # omitted (the missingness taxonomy requires "not applicable" to be
        # distinguishable from a feature that simply wasn't generated).
        features.extend(_personnel_features(conn, league, target_team_id, data_cutoff_at))
        features.extend(_opponent_and_schedule_features(conn, league, target_team_id, opponent_team_id, season, data_cutoff_at))

    return features
