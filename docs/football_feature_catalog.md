# SportsModel Football Feature Catalog

feature_set_version: **football-v1**

Auto-derived from `SportsModel/data_pipeline/features/registry.py` -- the registry is the machine-readable source of truth; this file is its human-readable mirror. Every feature here is computed only from the canonical normalized layer (`data/normalized/football.db`), gated through `SportsModel/data_pipeline/point_in_time.py`. No sportsbook odds, spreads, totals, closing lines, results, or settlement data is ever a computation input -- the normalized schema those features read from doesn't carry those columns at all.

## Missingness taxonomy

Every feature value is either present, or explicitly missing with one of four reasons (never silently converted to 0 or fabricated):

- `not_applicable` -- the feature doesn't apply to this league (e.g. NFL-only personnel features for NCAAF)
- `source_unavailable` -- the underlying data was never ingested for this team/season (e.g. no play-by-play normalized for that season)
- `insufficient_prior_games` -- not enough history yet this season (e.g. week 1 for a 5-game rolling window)
- `unknown` -- reserved fallback for a genuine computation failure; should not occur in practice

Every present value also carries `source_known_at` and `eligibility_class` (`historical` or `pregame`) recording exactly which point-in-time rule justified it, independently re-verified by the feature-store writer before the value is ever persisted (see `SportsModel/data_pipeline/feature_store.py`).

## Core team form

### `games_played_prior`
- **League applicability**: NFL, NCAAF
- **Definition**: Count of the team's own games with commence_time strictly before the cutoff, in the same season.
- **Source entities**: games
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: 0 is semantically correct for a team's first game of the season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_win_rate_3`
- **League applicability**: NFL, NCAAF
- **Definition**: Fraction of the team's most recent 3 prior games (same season) that were wins. Ties (push) count as 0.5.
- **Source entities**: games
- **Lookback/window**: last 3 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 3 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_win_rate_5`
- **League applicability**: NFL, NCAAF
- **Definition**: Fraction of the team's most recent 5 prior games (same season) that were wins. Ties (push) count as 0.5.
- **Source entities**: games
- **Lookback/window**: last 5 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 5 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_win_rate_10`
- **League applicability**: NFL, NCAAF
- **Definition**: Fraction of the team's most recent 10 prior games (same season) that were wins. Ties (push) count as 0.5.
- **Source entities**: games
- **Lookback/window**: last 10 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 10 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_point_diff_3`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean (own score - opponent score) over the most recent 3 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 3 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 3 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_point_diff_5`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean (own score - opponent score) over the most recent 5 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 5 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 5 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_point_diff_10`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean (own score - opponent score) over the most recent 10 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 10 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 10 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_points_scored_3`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean points scored over the most recent 3 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 3 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 3 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_points_scored_5`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean points scored over the most recent 5 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 5 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 5 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_points_scored_10`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean points scored over the most recent 10 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 10 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 10 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_points_allowed_3`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean points allowed over the most recent 3 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 3 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 3 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_points_allowed_5`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean points allowed over the most recent 5 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 5 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 5 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rolling_points_allowed_10`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean points allowed over the most recent 10 prior games (same season).
- **Source entities**: games
- **Lookback/window**: last 10 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if fewer than 10 prior games exist this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `is_home`
- **League applicability**: NFL, NCAAF
- **Definition**: 1 if target_team_id is the home team for the target game, else 0.
- **Source entities**: games
- **Lookback/window**: target game itself (pregame-known: the schedule)
- **Transformation version**: v1
- **Missingness semantics**: never null -- always determinable from the schedule
- **Point-in-time rule**: pregame: the schedule itself is known well before kickoff, not gated by is_visible_before_cutoff

### `rest_days`
- **League applicability**: NFL, NCAAF
- **Definition**: Days between the team's most recent prior game's commence_time and the target game's cutoff.
- **Source entities**: games
- **Lookback/window**: most recent 1 prior game
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if this is the team's first game of the season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `short_rest_indicator`
- **League applicability**: NFL, NCAAF
- **Definition**: 1 if rest_days < 6, else 0. Null exactly when rest_days is null.
- **Source entities**: games
- **Lookback/window**: derived from rest_days
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if rest_days is null
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

## Efficiency / play profile

### `off_yards_per_play_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean (total_yards / total_plays) across prior games with team_game_stats.
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

### `off_epa_per_play_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean of team_game_stats.epa_per_play across prior games (true EPA from the source, not a proxy).
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

### `success_rate_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean of team_game_stats.success_rate (fraction of offensive plays with epa > 0).
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

### `explosive_play_rate_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean of team_game_stats.explosive_play_rate (yards_gained >= 15, a single documented threshold).
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

### `third_down_conversion_rate_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean of team_game_stats.third_down_conversion_rate.
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

### `plays_per_game_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean total_plays (pace) across prior games with team_game_stats.
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

### `turnover_margin_season`
- **League applicability**: NFL, NCAAF
- **Definition**: Season-to-date mean (turnovers_forced - turnovers) per game across prior games with team_game_stats.
- **Source entities**: team_game_stats
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + source_unavailable if no prior game this season has team_game_stats
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

## Personnel / availability (NFL only)

### `injury_burden_count`
- **League applicability**: NFL
- **Definition**: Count of pregame-eligible injury reports for the team with report_status in {Out, Doubtful, Questionable}.
- **Source entities**: injuries
- **Lookback/window**: most recent known_at snapshot
- **Transformation version**: v1
- **Missingness semantics**: null + not_applicable for NCAAF; 0 is semantically correct for NFL if no qualifying reports exist
- **Point-in-time rule**: pregame: eligible when known_at <= data_cutoff_at, inclusive (point_in_time.is_visible_before_cutoff)

### `depth_chart_player_count`
- **League applicability**: NFL
- **Definition**: Count of distinct players in the team's most recent pregame-eligible depth chart snapshot.
- **Source entities**: depth_charts
- **Lookback/window**: most recent known_at snapshot
- **Transformation version**: v1
- **Missingness semantics**: null + not_applicable for NCAAF; null + source_unavailable for NFL if no snapshot is pregame-eligible
- **Point-in-time rule**: pregame: eligible when known_at <= data_cutoff_at, inclusive (point_in_time.is_visible_before_cutoff)

### `roster_continuity_rate`
- **League applicability**: NFL
- **Definition**: Fraction of players on the most recent pregame-eligible weekly roster who were also on the immediately prior known week's roster. CAVEAT (discovered empirically, see docs/football_dataset_coverage.md and the sanity report): the ingested nflverse weekly roster data is NOT a full snapshot every week -- it's heavily concentrated at week 1 and week 18 (roster cutdown/postseason) with only a handful of transaction-driven rows most other weeks. Mid-season values of this feature reflect overlap between two sparse transaction sets, not two full-roster snapshots, and are frequently 0.0 as a result -- this is a real property of the source data, not a computation bug.
- **Source entities**: rosters
- **Lookback/window**: 2 most recent known weeks (not necessarily adjacent -- weeks with no roster rows are skipped)
- **Transformation version**: v1
- **Missingness semantics**: null + not_applicable for NCAAF (no per-week roster signal at all); null + insufficient_prior_games if fewer than 2 pregame-eligible weekly snapshots exist
- **Point-in-time rule**: pregame: eligible when known_at <= data_cutoff_at, inclusive (point_in_time.is_visible_before_cutoff)

### `snap_share_avg_prior_game`
- **League applicability**: NFL
- **Definition**: Team-wide mean offense_pct across snap_counts rows from the most recent prior game.
- **Source entities**: snap_counts
- **Lookback/window**: most recent 1 prior game
- **Transformation version**: v1
- **Missingness semantics**: null + not_applicable for NCAAF; null + source_unavailable if the prior game has no snap_counts
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

## Opponent / schedule context

### `opponent_rolling_win_rate_5`
- **League applicability**: NFL, NCAAF
- **Definition**: Opponent's rolling_win_rate_5, computed identically to the team's own, as of the same cutoff.
- **Source entities**: games
- **Lookback/window**: opponent's last 5 games
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if the opponent has fewer than 5 prior games this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `strength_of_schedule_proxy`
- **League applicability**: NFL, NCAAF
- **Definition**: Mean, over the team's prior opponents this season, of each opponent's own rolling_win_rate_5 as of the time THAT matchup occurred (each sub-computation independently point-in-time gated -- never the opponent's current-as-of-target-cutoff record).
- **Source entities**: games
- **Lookback/window**: season-to-date
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if the team has no prior games this season
- **Point-in-time rule**: historical: eligible only from games with commence_time strictly earlier than data_cutoff_at (point_in_time.is_strictly_before_cutoff)

### `rest_days_differential`
- **League applicability**: NFL, NCAAF
- **Definition**: target_team's rest_days minus opponent's rest_days.
- **Source entities**: games
- **Lookback/window**: derived from rest_days for both teams
- **Transformation version**: v1
- **Missingness semantics**: null + insufficient_prior_games if either team's rest_days is null
- **Point-in-time rule**: derived from historical facts; same strictly-earlier rule applies to every input game

