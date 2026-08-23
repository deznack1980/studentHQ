"""Feature-family groupings for the NFL diagnostics-and-certification phase
(Priority 3: controlled feature-family ablation). Every one of the 30 NFL
registry features (`sportsmodel.data_pipeline.features.applicable_features`)
belongs to exactly one family here -- this is a small, fixed partition used
for controlled ablation experiments, not a basis for unrestricted feature
mining. See tests/test_nfl_diagnostics.py for the integrity check that this
partition still matches the live registry."""
from __future__ import annotations

TEAM_FORM: tuple[str, ...] = (
    "games_played_prior",
    "rolling_win_rate_3",
    "rolling_win_rate_5",
    "rolling_win_rate_10",
    "opponent_rolling_win_rate_5",
    "strength_of_schedule_proxy",
)

SCORING_MARGIN: tuple[str, ...] = (
    "rolling_point_diff_3",
    "rolling_point_diff_5",
    "rolling_point_diff_10",
    "rolling_points_scored_3",
    "rolling_points_scored_5",
    "rolling_points_scored_10",
    "rolling_points_allowed_3",
    "rolling_points_allowed_5",
    "rolling_points_allowed_10",
)

EFFICIENCY: tuple[str, ...] = (
    "off_yards_per_play_season",
    "off_epa_per_play_season",
    "success_rate_season",
    "explosive_play_rate_season",
    "third_down_conversion_rate_season",
    "turnover_margin_season",
    "plays_per_game_season",
)

REST_SCHEDULE: tuple[str, ...] = (
    "rest_days",
    "rest_days_differential",
    "short_rest_indicator",
    "is_home",
)

PERSONNEL: tuple[str, ...] = (
    "injury_burden_count",
    "depth_chart_player_count",
    "roster_continuity_rate",
    "snap_share_avg_prior_game",
)

FEATURE_FAMILIES: dict[str, tuple[str, ...]] = {
    "team_form": TEAM_FORM,
    "scoring_margin": SCORING_MARGIN,
    "efficiency": EFFICIENCY,
    "rest_schedule": REST_SCHEDULE,
    "personnel": PERSONNEL,
}


def all_family_features() -> tuple[str, ...]:
    """Union of every family, in family-declaration order. Should always
    equal the set of registry features applicable to NFL -- see the
    integrity test."""
    return tuple(f for family in FEATURE_FAMILIES.values() for f in family)


def family_of(feature_name: str) -> str:
    for family, features in FEATURE_FAMILIES.items():
        if feature_name in features:
            return family
    raise KeyError(f"{feature_name!r} is not assigned to any feature family")
