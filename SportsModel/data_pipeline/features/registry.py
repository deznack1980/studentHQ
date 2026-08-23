from __future__ import annotations

from dataclasses import dataclass

FEATURE_SET_VERSION = "football-v1"


@dataclass(frozen=True)
class FeatureDefinition:
    feature_name: str
    league_applicability: tuple[str, ...]
    definition: str
    source_entities: tuple[str, ...]
    lookback_window: str
    missingness_semantics: str
    point_in_time_rule: str
    transformation_version: str = "v1"
    feature_set_version: str = FEATURE_SET_VERSION


_BOTH = ("NFL", "NCAAF")
_HIST = "historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)"
_PREGAME = "pregame: eligible when known_at <= data_cutoff_at, inclusive (point_in_time.is_visible_before_cutoff)"
_DERIVED_HIST = "derived from historical facts; same strictly-earlier rule applies to every input game"

FEATURE_REGISTRY: tuple[FeatureDefinition, ...] = (
    # ---- Core team form (both leagues; based on `games`, so covers the full
    #      ingested season range regardless of play-by-play availability) ----
    FeatureDefinition(
        "games_played_prior", _BOTH,
        "Count of the team's own games with commence_time strictly before the cutoff, in the same season.",
        ("games",), "season-to-date", "0 is semantically correct for a team's first game of the season", _HIST,
    ),
    *[
        FeatureDefinition(
            f"rolling_win_rate_{w}", _BOTH,
            f"Fraction of the team's most recent {w} prior games (same season) that were wins. Ties (push) count as 0.5.",
            ("games",), f"last {w} games", f"null + insufficient_prior_games if fewer than {w} prior games exist this season", _HIST,
        ) for w in (3, 5, 10)
    ],
    *[
        FeatureDefinition(
            f"rolling_point_diff_{w}", _BOTH,
            f"Mean (own score - opponent score) over the most recent {w} prior games (same season).",
            ("games",), f"last {w} games", f"null + insufficient_prior_games if fewer than {w} prior games exist this season", _HIST,
        ) for w in (3, 5, 10)
    ],
    *[
        FeatureDefinition(
            f"rolling_points_scored_{w}", _BOTH,
            f"Mean points scored over the most recent {w} prior games (same season).",
            ("games",), f"last {w} games", f"null + insufficient_prior_games if fewer than {w} prior games exist this season", _HIST,
        ) for w in (3, 5, 10)
    ],
    *[
        FeatureDefinition(
            f"rolling_points_allowed_{w}", _BOTH,
            f"Mean points allowed over the most recent {w} prior games (same season).",
            ("games",), f"last {w} games", f"null + insufficient_prior_games if fewer than {w} prior games exist this season", _HIST,
        ) for w in (3, 5, 10)
    ],
    FeatureDefinition(
        "is_home", _BOTH, "1 if target_team_id is the home team for the target game, else 0.",
        ("games",), "target game itself (pregame-known: the schedule)", "never null -- always determinable from the schedule",
        "pregame: the schedule itself is known well before kickoff, not gated by is_visible_before_cutoff",
    ),
    FeatureDefinition(
        "rest_days", _BOTH, "Days between the team's most recent prior game's commence_time and the target game's cutoff.",
        ("games",), "most recent 1 prior game", "null + insufficient_prior_games if this is the team's first game of the season", _HIST,
    ),
    FeatureDefinition(
        "short_rest_indicator", _BOTH, "1 if rest_days < 6, else 0. Null exactly when rest_days is null.",
        ("games",), "derived from rest_days", "null + insufficient_prior_games if rest_days is null", _DERIVED_HIST,
    ),

    # ---- Efficiency / play profile (needs team_game_stats, i.e. play-by-play
    #      coverage for that season -- NFL 2025 only, NCAAF 2021 only right now) ----
    FeatureDefinition(
        "off_yards_per_play_season", _BOTH, "Season-to-date mean (total_yards / total_plays) across prior games with team_game_stats.",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),
    FeatureDefinition(
        "off_epa_per_play_season", _BOTH, "Season-to-date mean of team_game_stats.epa_per_play across prior games (true EPA from the source, not a proxy).",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),
    FeatureDefinition(
        "success_rate_season", _BOTH, "Season-to-date mean of team_game_stats.success_rate (fraction of offensive plays with epa > 0).",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),
    FeatureDefinition(
        "explosive_play_rate_season", _BOTH, "Season-to-date mean of team_game_stats.explosive_play_rate (yards_gained >= 15, a single documented threshold).",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),
    FeatureDefinition(
        "third_down_conversion_rate_season", _BOTH, "Season-to-date mean of team_game_stats.third_down_conversion_rate.",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),
    FeatureDefinition(
        "turnover_margin_season", _BOTH, "Season-to-date mean (turnovers_forced - turnovers) per game across prior games with team_game_stats.",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),
    FeatureDefinition(
        "plays_per_game_season", _BOTH, "Season-to-date mean total_plays (pace) across prior games with team_game_stats.",
        ("team_game_stats",), "season-to-date", "null + source_unavailable if no prior game this season has team_game_stats", _DERIVED_HIST,
    ),

    # ---- Personnel / availability (NFL only) ----
    FeatureDefinition(
        "injury_burden_count", ("NFL",), "Count of pregame-eligible injury reports for the team with report_status in {Out, Doubtful, Questionable}.",
        ("injuries",), "most recent known_at snapshot", "null + not_applicable for NCAAF; 0 is semantically correct for NFL if no qualifying reports exist", _PREGAME,
    ),
    FeatureDefinition(
        "depth_chart_player_count", ("NFL",), "Count of distinct players in the team's most recent pregame-eligible depth chart snapshot.",
        ("depth_charts",), "most recent known_at snapshot", "null + not_applicable for NCAAF; null + source_unavailable for NFL if no snapshot is pregame-eligible", _PREGAME,
    ),
    FeatureDefinition(
        "roster_continuity_rate", ("NFL",),
        "Fraction of players on the most recent pregame-eligible weekly roster who were also on the immediately prior "
        "known week's roster. CAVEAT (discovered empirically, see docs/football_dataset_coverage.md and the sanity "
        "report): the ingested nflverse weekly roster data is NOT a full snapshot every week -- it's heavily "
        "concentrated at week 1 and week 18 (roster cutdown/postseason) with only a handful of transaction-driven "
        "rows most other weeks. Mid-season values of this feature reflect overlap between two sparse transaction "
        "sets, not two full-roster snapshots, and are frequently 0.0 as a result -- this is a real property of the "
        "source data, not a computation bug.",
        ("rosters",), "2 most recent known weeks (not necessarily adjacent -- weeks with no roster rows are skipped)",
        "null + not_applicable for NCAAF (no per-week roster signal at all); "
        "null + insufficient_prior_games if fewer than 2 pregame-eligible weekly snapshots exist", _PREGAME,
    ),
    FeatureDefinition(
        "snap_share_avg_prior_game", ("NFL",), "Team-wide mean offense_pct across snap_counts rows from the most recent prior game.",
        ("snap_counts",), "most recent 1 prior game", "null + not_applicable for NCAAF; null + source_unavailable if the prior game has no snap_counts", _HIST,
    ),

    # ---- Opponent / schedule context ----
    FeatureDefinition(
        "opponent_rolling_win_rate_5", _BOTH, "Opponent's rolling_win_rate_5, computed identically to the team's own, as of the same cutoff.",
        ("games",), "opponent's last 5 games", "null + insufficient_prior_games if the opponent has fewer than 5 prior games this season", _HIST,
    ),
    FeatureDefinition(
        "strength_of_schedule_proxy", _BOTH,
        "Mean, over the team's prior opponents this season, of each opponent's own rolling_win_rate_5 as of the time THAT matchup occurred "
        "(each sub-computation independently point-in-time gated -- never the opponent's current-as-of-target-cutoff record).",
        ("games",), "season-to-date", "null + insufficient_prior_games if the team has no prior games this season", _HIST,
    ),
    FeatureDefinition(
        "rest_days_differential", _BOTH, "target_team's rest_days minus opponent's rest_days.",
        ("games",), "derived from rest_days for both teams", "null + insufficient_prior_games if either team's rest_days is null", _DERIVED_HIST,
    ),
)


def get_feature_definition(feature_name: str) -> FeatureDefinition:
    for fd in FEATURE_REGISTRY:
        if fd.feature_name == feature_name:
            return fd
    raise KeyError(f"No feature definition for {feature_name!r}")


def applicable_features(league: str) -> tuple[FeatureDefinition, ...]:
    return tuple(fd for fd in FEATURE_REGISTRY if league in fd.league_applicability)
