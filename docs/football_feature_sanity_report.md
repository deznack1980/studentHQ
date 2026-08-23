# SportsModel Football Feature Set v1 — empirical sanity report

Generated 2026-08-23 against a full, verified regeneration of
`data/normalized/football.db`'s `feature_store` table (feature_set_version
`football-v1`). No feature selection or target-correlation analysis was
performed — this is a data-quality characterization only, per
`docs/FOOTBALL_FEATURE_PHASE.md`.

## Feature row counts by league

| League | Team-game rows | Games covered | feature_store rows | Rejected by the leakage guard |
|---|---|---|---|---|
| NFL | 14,578 (7,289 games × 2) | 7,289 / 7,289 | 655,776 | 0 |
| NCAAF | 12,478 (6,239 games × 2) | 6,239 / 6,239 | 591,919 | 0 |

30 distinct v1 feature_names generated per league (all of `FEATURE_REGISTRY`
applies to both, with NFL-only personnel features explicitly represented as
`not_applicable` for NCAAF rather than omitted).

## Two real bugs found and fixed by this exercise

1. **`injury_burden_count` mislabeled eligibility_class.** The first full
   NFL run hit 1,524 `LeakageRejectedError`s: a game that happens to be the
   first game of its week has an injury-report `known_at` approximation
   that exactly equals its own kickoff, and the feature was labeled
   `"historical"` (strict `<`) when its underlying data was gated by the
   inclusive pregame rule (`<=`). The feature-store writer correctly
   rejected the whole affected team-game batch rather than writing a
   self-inconsistent row — **no leakage occurred**, real rows were just
   dropped. Fixed by relabeling the feature `"pregame"` (matching how its
   value is actually computed); regenerated with 0 rejections.
2. **NCAAF `down`/`distance` column mapping.** `third_down_conversion_rate_season`
   was 100% missing for NCAAF while every sibling `team_game_stats`-derived
   feature was only 83% missing — a strong signal, not just noise. Root
   cause: `normalize_plays` read the bare `down`/`distance` columns from the
   raw PBP file, which are almost entirely null in this source (confirmed:
   130,088/137,046 null, and every non-null value was `down=1`, clearly not
   real per-play tracking). `start.down`/`start.distance` are the actual
   populated fields (0 nulls, realistic 1st–4th-down distribution:
   55,727/36,827/23,861/14,148). Fixed, backfilled, and NCAAF's rate is now
   83% missing — consistent with its siblings.

Both are covered by new regression tests
(`tests/test_football_features_v1.py::PersonnelCutoffTests::test_injury_burden_count_at_the_boundary_writes_successfully_through_the_feature_store`,
`tests/test_normalize.py::NcaafDownDistanceColumnTests`).

## Missingness rate by feature

Full per-feature counts are reproducible via the query pattern in
`generate_football_features.py`'s output; the shape is consistent and
explainable across both leagues:

- **`games_played_prior`, `is_home`**: 0% missing for both leagues (always determinable from the schedule).
- **`injury_burden_count`**: 0% missing for NFL (always computable, possibly 0); 100% `not_applicable` for NCAAF.
- **Rolling-window features (win rate, point diff, scored, allowed)**: missingness rises with window size, as expected — `_3` ≈ 21–27%, `_5` ≈ 32–44%, `_10` ≈ 61–88% (`insufficient_prior_games`, mostly early-season rows and the 6-team-max realistic ceiling within a season).
- **`team_game_stats`-derived efficiency features** (yards/play, EPA/play, success rate, explosive-play rate, third-down rate, pace, turnover margin): 96.3% missing for NFL, 83.0% for NCAAF — both `source_unavailable`, reflecting that play-by-play was only ingested for one season per league (2025 for NFL, 2021 for NCAAF) against the full multi-season `games` history.
- **NFL personnel features** (`depth_chart_player_count`, `roster_continuity_rate`, `snap_share_avg_prior_game`): 92–96% missing, `source_unavailable`/`insufficient_prior_games` — these entities were also only ingested for 2025.
- **`strength_of_schedule_proxy`**: two distinct missing reasons appear (`insufficient_prior_games` when the team itself has no history yet; `source_unavailable` when it does but none of its past opponents' sub-lookups resolved) — the taxonomy is working as intended, not collapsing distinct causes into one bucket.

## Value distributions (sample)

| Feature | League | n | min | median | max | stdev |
|---|---|---|---|---|---|---|
| rolling_win_rate_5 | NFL | 9,884 | 0.00 | 0.60 | 1.00 | 0.27 |
| rolling_win_rate_5 | NCAAF | 6,934 | 0.00 | 0.60 | 1.00 | 0.30 |
| rolling_point_diff_5 | NFL | 9,884 | -27.6 | 0.4 | 28.0 | 8.14 |
| rolling_point_diff_5 | NCAAF | 6,934 | -61.8 | 1.6 | 60.2 | 16.30 |
| off_epa_per_play_season | NFL | 538 | -0.219 | 0.019 | 0.340 | 0.088 |
| off_epa_per_play_season | NCAAF | 2,117 | -0.697 | -0.013 | 0.482 | 0.153 |
| success_rate_season | NFL | 538 | 0.325 | 0.470 | 0.575 | 0.035 |
| success_rate_season | NCAAF | 2,117 | 0.111 | 0.421 | 0.638 | 0.069 |
| turnover_margin_season | NFL | 538 | -3.0 | 0.0 | 3.0 | 0.72 |
| turnover_margin_season | NCAAF | 2,117 | -5.0 | 0.0 | 4.0 | 1.27 |
| rest_days | NFL | 13,716 | 3.67 | 7.0 | 21.0 | 2.10 |
| rest_days | NCAAF | 11,329 | 0.04 | 7.0 | 35.3 | 2.73 |

All ranges are football-plausible: win rates in [0,1], EPA/play in the
low tenths, success rates ~30–65%, rest_days clustering at 7 (standard
weekly cadence) with legitimate outliers at bye weeks / bowl-season gaps.

## Near-constant features

**`roster_continuity_rate` (NFL) is constant at 0.0 across all 990 rows
where it has a value.** Investigated, not a bug: the ingested nflverse
weekly roster data is heavily concentrated at week 1 and week 18 with only
sparse transaction-driven rows most other weeks (see
`docs/football_feature_catalog.md`'s caveat on this feature). Mid-season
values compare two nearly-disjoint transaction sets, so near-zero overlap is
the expected, honest result of the source's actual granularity — not
something to paper over. Flagged clearly rather than hidden.

## Outlier scan (|z-score| > 6)

- `injury_burden_count` (NFL): 46 values in the 27–34 range. Plausible for a
  53-man-roster team accumulating minor designations across a full season;
  not investigated further as fabricated/corrupted, but worth a closer look
  before this feature is ever used predictively.
- `rest_days` (NFL: 3 values at 21; NCAAF: 51 values up to ~30): consistent
  with bye weeks (NFL) and bowl-season gaps (NCAAF) — expected, not corruption.
- `plays_per_game_season` (NCAAF): 1 value at 17.0 (very low pace) — a single
  data point, likely one truncated/weather-shortened game in the source;
  not systemic, noted for awareness only.
- `rest_days_differential` (NCAAF): 10 values in the ±21–23 range — mirrors
  the `rest_days` outliers above (one side of a mismatch is a bye/bowl gap).

No values were found outside physically-possible ranges (e.g. no negative
counts, no win rates outside [0,1], no probabilities outside [0,1]).

## Feature coverage differences: NFL vs NCAAF

- **NFL has strictly more coverage** for personnel features (NCAAF has none
  at all — no injuries/depth_charts/snap_counts source exists).
- **NCAAF has proportionally better `team_game_stats` coverage** (83%
  present-eligible vs NFL's 96% missing) only because NCAAF's single
  ingested PBP season (2021) has more games with less concentration than
  NFL's single season (2025) relative to each league's full `games` history
  depth (NFL games go back to 2000; NCAAF only to 2021).
- **Core team-form features (rolling win rate, point diff, rest days) have
  comparable missingness patterns** across both leagues, since these derive
  from `games` alone, which has broader season coverage than play-by-play
  for both leagues.

## What this report does not do

No feature was selected, ranked, or evaluated against any target outcome.
No model was trained. This is exclusively a reproducibility/coverage/
plausibility characterization, per the phase's stop condition.
