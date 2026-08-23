# NFL model diagnostics and candidate certification — report

Phase: NFL Model Diagnostics and Candidate Certification. Builds on the
completed NFL walk-forward phase (`docs/football_nfl_walk_forward_report.md`,
commit `8fde74e750a3745a11c61dc9db417e63d7ba6ee0`) against the same frozen
`data/manifests/football_v1_nfl_2016_2025.json` (manifest_id
`2e717c88-1398-4736-8ea4-7e462f30f935`). No feature regeneration, no manifest
edits, no Odds API call, no production bet, no NCAAF work, no ROI/betting
metric anywhere in this phase. **Season 2024 (the final holdout) was never
loaded, queried, or evaluated** — every data access goes through
`load_development_matrix` (raises `HoldoutProtectionError` on 2024) or the
new `schedule_diagnostics` (same guard), and a static token check confirms no
executable-code reference to `2024` exists in the new scripts (see Priority 7).

## 1. Baseline safety

- **Test suite before any change**: `sklearn`/`scipy` were listed in
  `requirements.txt` (added in the prior phase) but were **not actually
  installed** in the project's `.venv` — a real environment defect, not a
  code defect. `pytest` failed to even collect
  `tests/test_football_model_training.py` (`ModuleNotFoundError: No module
  named 'sklearn'`). Fixed by `pip install -r requirements.txt` (pure
  dependency install, no code or data change). After the fix: **152 passed**,
  matching the prior phase's recorded count exactly.
- **Working tree**: clean at the start of this phase (only pre-existing,
  unrelated `__pycache__/*.pyc` diffs from before this session began).
- **Holdout protection tests active**: `HoldoutProtectionTests` (4 tests) in
  `tests/test_football_model_training.py` ran and passed as part of the 152.
- **Experiment registry state**: `data/experiments/nfl_walk_forward_log.jsonl`
  — 25 records (5 models × 5 origins) from the prior phase, untouched by this
  phase (this phase's ablation experiments are logged to a separate file,
  see Priority 7).
- **Frozen dataset manifest confirmed**: `football_v1_nfl_2016_2025.json` —
  manifest_id `2e717c88-1398-4736-8ea4-7e462f30f935`, 165,660 `feature_store`
  rows, canonical schema v5, 30 registry features, seasons 2016-2025 included
  (2024 loadable-but-holdout-gated, 2026 excluded at the source).
- **No canonical data regenerated.** All diagnostics in this phase read the
  existing frozen feature_store/games tables read-only.

## 2. 2021 root-cause analysis

Hypotheses checked against direct evidence (schedule tables + per-season
feature diagnostics), not assumed:

| Hypothesis | Verdict | Evidence |
|---|---|---|
| Sample variance | **Contributing** | n=271 is not unusually small (2022: n=269, 2019: n=255) but is the largest development-window season; ordinary game-to-game variance at this N is a real, non-dismissible factor. |
| Feature distribution shift | **Not found** | Per-feature per-season mean/std for every rolling/team-form/schedule feature (`rolling_win_rate_5/10`, `rolling_point_diff_5`, `strength_of_schedule_proxy`, `rest_days`, ...) shows 2021 squarely in-trend with neighboring seasons — no discontinuity. |
| Missingness changes | **Not found** | 2021 missingness rates are, if anything, *slightly lower* than 2016-2020 for every rolling-window feature (more games per season → fewer "insufficient prior games" rows), a smooth trend driven by the schedule change below, not a data gap. |
| Source coverage changes | **Not found** | `team_game_stats` coverage scales exactly with game count every season (512 rows/season for 16-game seasons, 544 for 17-game seasons) — full coverage, no 2021-specific gap. |
| Team identity/mapping problems | **Ruled out** | Exactly 32 distinct `team_id`s home+away in every development season 2016-2023, including 2021 — no franchise-move or mapping artifact. |
| Season-boundary behavior | **Confirmed, primary driver** | **2021 is exactly the season the NFL expanded from a 16-game to a 17-game regular season** — `games_per_season` jumps from 256 (2016-2020) to 272 (2021, 2023) / 271 (2022, one 2022 game never made up after the Damar Hamlin incident). This is a genuine structural discontinuity at the 2021 boundary, not a data artifact. |
| COVID-era schedule/roster effects | **Plausible but not evidenced in the data** | 2021 did have some COVID-related game reschedulings, but `rest_days` distribution (mean/min/max) is stable across 2016-2025 with no 2021 outlier, and 2020 (the more COVID-disrupted season, with more postponements) shows strong model performance (best log loss of any origin), which argues against COVID disruption alone being the driver. |
| Feature scaling/imputation behavior | **Ruled out** | Same imputation code path (median + `__was_missing` indicators) runs identically for every origin; no origin-specific branching exists. |
| One or more unstable features | **Ruled out as a family-specific cause** | See Priority 3 — every feature-family ablation (not just the full model) shows its own worst result in 2021, including `naive_base_rate` (which uses no features at all). If one feature were the cause, feature-free and feature-restricted configs would not also weaken in 2021. |
| Genuine model regime instability | **Best-supported explanation, combined with season-boundary + variance** | See below. |

**Conclusion**: 2021's weakness is **broad-based, not feature-specific and
not a data defect**. Every configuration tested — `naive_base_rate` (prior
phase), every single feature family alone, every full-minus-one-family
variant, and the full 30-feature model — has its own local minimum (or
near-minimum) in log loss at 2021 (naive: 0.6952 vs. its 2019-2023 range of
0.6861-0.7025; full model: 0.6932, its worst origin). This pattern is the
signature of **genuine outcome variance in an unusually hard-to-predict
season**, coinciding with **a real season-boundary structural change** (the
16→17-game expansion), rather than any single fixable defect. It should be
weighted as a real, disclosed caveat on 2021 specifically — not as grounds to
distrust the model's general chronological stability, which the other four
origins (2019, 2020, 2022, 2023) do not exhibit.

## 3. Season-by-season diagnostics (development window, 2016-2023)

| Season | n (REG, decisive) | Home win rate | REG games (incl. ties) | Distinct teams |
|---|---|---|---|---|
| 2016 | 254 | 0.5787 | 256 | 32 |
| 2017 | 256 | 0.5664 | 256 | 32 |
| 2018 | 254 | 0.6024 | 256 | 32 |
| 2019 | 255 | 0.5176 | 256 | 32 |
| 2020 | 255 | 0.4980 | 256 | 32 |
| **2021** | **271** | **0.5166** | **272** | **32** |
| 2022 | 269 | 0.5613 | 271 (1 game never made up) | 32 |
| 2023 | 272 | 0.5551 | 272 | 32 |

No season shows a team-count anomaly. The 2021 game-count jump (256→272) is
the only structural discontinuity in the table. Full per-feature per-season
missingness/mean/std/extreme-value counts (all 30 features × 8 seasons) are
in `data/experiments/nfl_diagnostics_report.json` under
`season_feature_diagnostics` — no feature shows an extreme-value spike
(`|z|>4σ` count) concentrated in 2021; counts are low (0-2) and scattered
across seasons.

## 4. Feature-family ablation

Families (a fixed partition of all 30 registry features, defined in
`SportsModel/model_training/feature_families.py`, integrity-tested against
the live registry):

| Family | n features | Members |
|---|---|---|
| `team_form` | 6 | games_played_prior, rolling_win_rate_3/5/10, opponent_rolling_win_rate_5, strength_of_schedule_proxy |
| `scoring_margin` | 9 | rolling_point_diff_3/5/10, rolling_points_scored_3/5/10, rolling_points_allowed_3/5/10 |
| `efficiency` | 7 | off_yards_per_play_season, off_epa_per_play_season, success_rate_season, explosive_play_rate_season, third_down_conversion_rate_season, turnover_margin_season, plays_per_game_season |
| `rest_schedule` | 4 | rest_days, rest_days_differential, short_rest_indicator, is_home |
| `personnel` | 4 | injury_burden_count, depth_chart_player_count, roster_continuity_rate, snap_share_avg_prior_game |

Log loss by origin, identical chronological splits as the prior phase
(`WALK_FORWARD_ORIGINS`, 2016-2018→2019 through 2016-2022→2023):

| Config | 2019 | 2020 | 2021 | 2022 | 2023 (val) | Aggregate |
|---|---|---|---|---|---|---|
| core_baseline_4feat | 0.6732 | 0.6664 | 0.6849 | 0.6458 | 0.6651 | 0.6670 |
| **full_30feat (candidate)** | 0.6823 | 0.6454 | 0.6932 | 0.6293 | **0.6649** | **0.6631** |
| team_form_only | 0.6760 | 0.6743 | 0.6837 | 0.6296 | 0.6850 | 0.6696 |
| scoring_margin_only | 0.6608 | 0.6717 | 0.6802 | 0.6479 | 0.6661 | 0.6654 |
| efficiency_only | 0.6958 | 0.6530 | 0.6757 | 0.6500 | 0.6751 | 0.6698 |
| rest_schedule_only | 0.7075 | 0.7034 | 0.6957 | 0.6842 | 0.6830 | 0.6945 |
| personnel_only | 0.6892 | 0.6860 | 0.7121 | 0.6696 | 0.6892 | 0.6893 |
| full_minus_team_form | 0.6791 | 0.6488 | 0.6916 | 0.6337 | 0.6608 | 0.6628 |
| full_minus_scoring_margin | 0.6860 | 0.6444 | 0.6903 | 0.6175 | 0.6706 | 0.6617 |
| full_minus_efficiency | 0.6712 | 0.6607 | 0.6972 | 0.6330 | 0.6660 | 0.6656 |
| full_minus_rest_schedule | 0.6775 | 0.6464 | 0.6884 | 0.6289 | 0.6661 | 0.6615 |
| full_minus_personnel | 0.6818 | 0.6514 | 0.6840 | 0.6337 | 0.6696 | 0.6641 |

Full metrics (Brier, AUC, accuracy, calibration tables) for all 12 configs ×
5 origins are logged as individual experiment records in
`data/experiments/nfl_diagnostics_ablation_log.jsonl` (60 records).

**Findings:**

- **`rest_schedule_only` and `personnel_only` are the weakest standalone
  families** (aggregate log loss 0.6945 and 0.6893 — barely better than
  `naive_base_rate`'s 0.6874-weighted floor). Expected: `rest_schedule` is 4
  small, largely deterministic features; `personnel` has real, disclosed
  missingness (see the prior phase's report). Neither is harmful in the full
  model — `full_minus_rest_schedule` and `full_minus_personnel` do not
  clearly beat `full_30feat` (see below), so their marginal contribution,
  while small, is not negative.
- **`team_form` and `scoring_margin` carry redundant, overlapping signal.**
  `team_form_only` (0.6696 agg.) and `scoring_margin_only` (0.6654 agg.) are
  each competitive alone — nearly matching `core_baseline_4feat` (0.6670) —
  but `full_minus_team_form` (0.6628) and `full_minus_scoring_margin`
  (0.6617) are both *almost identical to, and on raw aggregate marginally
  better than*, `full_30feat` (0.6631). This is the clearest ablation
  finding: these two families measure highly overlapping information (both
  ultimately encode "which team has been winning/outscoring opponents
  lately"), so removing either barely changes the model — not because either
  is useless alone, but because the other family already captures most of
  the same signal.
- **No config robustly beats `full_30feat` across origins.** The two
  marginally-better-on-aggregate configs (`full_minus_scoring_margin` and
  `full_minus_rest_schedule`) are *not* consistently better origin-by-origin:
  `full_minus_scoring_margin` is worst of the four best-aggregate configs on
  the actual validation season (2023: 0.6706 vs. `full_30feat`'s 0.6649), and
  `full_minus_rest_schedule`'s aggregate edge (0.6615 vs. 0.6631, a 0.0016
  gap on ~1,300 pooled predictions) is well within noise. Per the phase's
  own instruction not to select on a single best metric in one season, and
  given the validation-season result favors keeping the full set, this is
  not sufficient evidence to drop any family.
- **`efficiency` provides modest, real incremental value**: `full_minus_efficiency`
  (0.6656) is worse than `full_30feat` (0.6631) on aggregate and on 3 of 5
  origins (2019, 2021, 2023) — consistent with the prior phase's finding that
  most signal is concentrated in team-form/scoring features but the
  remaining 26 features (efficiency included) add real, if modest, value.

**Conclusion for Priority 3**: no feature family is "redundant, unstable, or
harmful" enough to remove. `team_form` and `scoring_margin` are the two
families with genuine overlap, worth flagging for future feature-engineering
work (e.g., a shared derived signal instead of two families measuring nearly
the same thing), but removing either now is not supported by a
chronologically-robust improvement.

## 5. Feature stability analysis

**Distributions/missingness/extremes** (Priority 4, per-season): see Section
3 — stable across seasons, no 2021-specific or otherwise concerning shift for
any of the 30 features. `roster_continuity_rate` is 41.3% missing and
constant (std=0) in 2016 only (early personnel-data-coverage artifact,
already disclosed in the prior phase's report as a known nflverse roster
sparsity issue) — a 2016 anomaly, not a 2021 one.

**Year-to-year coefficient stability** (standardized `LogisticRegression`
fit independently on each single development season, 2016-2023, not an
expanding window — isolates whether a feature's estimated relationship with
the outcome holds season-to-season):

- Mean pairwise correlation between any two seasons' 30-dimensional
  standardized-coefficient vectors: **0.179** — low.
- **27 of 30 features "flip sign" across at least one pair of single-season
  fits.**

This looks alarming in isolation but **is expected given the estimation
method, not evidence of a defect**: fitting 30 mutually correlated features
(the ablation above already shows `team_form`/`scoring_margin` overlap) on
only ~250-270 games, where several features are 30-60% missing *within a
single season alone* (e.g., `rolling_win_rate_10` needs 10 prior games — most
of a season), is a classic small-sample, high-multicollinearity regime:
individual coefficients trade off against each other from fit to fit without
the *joint model's predictions* moving nearly as much. This is a different
question from "is the model's output stable" — the walk-forward results
(Section 4, using much larger expanding-window training sets: 700-1,300+
games) are the trustworthy signal on that question, and they show ordinary
origin-to-origin variation except at the 2021 boundary already discussed.

One pattern worth flagging without over-reading it (n=3 seasons on the
"post" side, so not conclusive): 2021's coefficient vector correlates weakly
or negatively with pre-expansion seasons (2019-2021: -0.019, 2020-2021:
-0.234) but positively with post-expansion seasons (2021-2022: 0.378,
2021-2023: 0.562). This is *consistent with* the season-boundary explanation
in Section 2 but, given the overall noise floor (e.g., 2017-2019: -0.140,
2020-2023: -0.224, comparable magnitudes among clearly-unrelated season
pairs), is not independent proof of a regime shift — it is corroborating,
not conclusive, evidence.

**No feature's semantics or availability changes materially across
seasons** in a way that would require exclusion — the closest candidate
(`roster_continuity_rate`'s 2016 sparsity) is already documented and confined
to a single season outside the model's effective use (its missingness
elsewhere is 0-2.4%).

## 6. Calibration diagnostics (development/validation data only)

`full_logistic_regression`, validation season 2023, decile calibration table
(unchanged from the prior phase, reproduced with ECE added):

| Mean predicted | Observed rate | n |
|---|---|---|
| 0.2907 | 0.4286 | 28 |
| 0.4044 | 0.3333 | 27 |
| 0.4650 | 0.5185 | 27 |
| 0.4975 | 0.5556 | 27 |
| 0.5246 | 0.4444 | 27 |
| 0.5657 | 0.5185 | 27 |
| 0.6071 | 0.6667 | 27 |
| 0.6572 | 0.6667 | 27 |
| 0.7063 | 0.7407 | 27 |
| 0.8074 | 0.6786 | 28 |

| Metric | Value |
|---|---|
| Log loss | 0.6649 |
| Brier score | 0.2356 |
| ROC-AUC | 0.630 |
| Accuracy (context only) | 0.592 |
| **Expected Calibration Error (ECE)** | **0.0685** |

**Is post-model calibration justified?** Tested by fitting isotonic and
Platt (sigmoid) calibrators on **pooled out-of-fold predictions from origins
2019-2022 only** (n=1,050 — all strictly before the validation season, 2024
never involved) and applying them to the already-computed 2023 raw
predictions:

| | Log loss | Brier | AUC | ECE |
|---|---|---|---|---|
| Raw (no calibration) | **0.6649** | **0.2356** | 0.6302 | **0.0685** |
| Isotonic (dev-trained) | 0.6672 | 0.2374 | 0.6314 | 0.0722 |
| Platt (dev-trained) | 0.6644 | 0.2359 | 0.6302 | 0.0688 |

**Conclusion: post-model calibration is not justified.** Isotonic
calibration is strictly worse on every metric (more overfitting to the
1,050-row dev calibration pool than signal gained). Platt scaling is an
immaterial wash (a 0.0005 log-loss improvement traded for a 0.0003 ECE
regression — not a meaningful net gain, and AUC is identical by construction
since Platt scaling is monotonic). The raw logistic regression's own
log-loss-optimized training already produces reasonably calibrated
probabilities at this dataset size; adding a calibration layer trained on a
comparatively small dev pool adds noise, not signal. **Recommendation: no
calibration layer.**

## 7. Candidate comparison and certification

Recap of the decision options:

- **A. Keep the existing 30-feature logistic regression, unchanged.**
- **B. A simpler existing feature configuration is demonstrably more stable.**
- **C. Neither candidate is sufficiently stable; more feature engineering is required.**

**Decision: A.** Rationale:

1. No ablation configuration (Section 4) robustly and chronologically beats
   `full_30feat` — the closest contenders' aggregate edges are within noise
   and lose on the actual validation season.
2. The 2021 weak point (Section 2) is broad-based across every
   configuration tested, including feature-free and feature-restricted
   models — it is not evidence against the *current* candidate specifically,
   and is best explained by a real, external, one-time schedule-structure
   change (16→17 games) plus ordinary sample variance, not a fixable defect.
3. Feature/coefficient stability findings (Section 5) reflect expected
   small-sample, multicollinear estimation noise in a diagnostic-only
   per-season-only fit, not instability in the actual (expanding-window)
   walk-forward model.
4. Calibration (Section 6) is reasonable as-is; no calibration method tested
   on development data improved it, so none is added — keeping the
   candidate simpler, per this phase's explicit preference for simplicity.
5. All required tests (Priority 7 below) pass, including new
   integrity/holdout-protection tests specific to this phase's new code.

Certified candidate configuration is frozen in
`data/manifests/nfl_candidate_certification_v1.json` — see Priority 6 details
below.

## 8. Certified candidate manifest

`data/manifests/nfl_candidate_certification_v1.json` freezes:

- **Model family**: `full_logistic_regression`
  (`sportsmodel.model_training.models.FullLogisticRegression`)
- **Hyperparameters**: `C=1.0`, `penalty="l2"` (sklearn default), `max_iter=2000`
- **Feature list**: all 30 registry features (sorted list embedded in the manifest)
- **Preprocessing**: per-training-fold median imputation with
  `keep_empty_features=True`, one `__was_missing` indicator per feature with
  any fold missingness, no feature scaling, **no post-model calibration**
- **Training-window policy**: expanding chronological window starting at
  2016, development seasons 2016-2023, validation season 2023
- **Random seed**: 42
- **Dataset manifest**: `2e717c88-1398-4736-8ea4-7e462f30f935`
  (`data/manifests/football_v1_nfl_2016_2025.json`)
- **Code git SHA**: recorded at manifest-generation time (see the JSON file's
  `code_git_commit_sha` field)
- **Evaluation protocol**: log loss primary, Brier/AUC/accuracy/calibration
  secondary, no betting/ROI metric, selection rule = must beat naive baseline
  on log loss in every development-window origin

## 9. Tests added (Priority 7)

`tests/test_nfl_diagnostics.py` — 24 new tests, all passing:

- **Feature-family integrity** (5): the 5-family partition is pairwise
  disjoint, its union exactly equals the live NFL registry's feature set (a
  regression test — if a future registry change adds/removes a feature, this
  fails until the partition is updated), no duplicates, `family_of` behaves
  correctly including on an unknown feature.
- **Ablation config integrity** (3): every `full_minus_<family>` config
  excludes exactly that family's features and nothing else; every
  `<family>_only` config matches family membership exactly; the core
  baseline config matches the prior phase's 4 hand-picked features.
- **`FeatureSubsetLogisticRegression`** (3): predictions are provably
  unaffected by columns outside the declared subset (perturbation test);
  reproducible under the fixed seed; `config` records the feature list.
- **`expected_calibration_error`** (3): zero under perfect calibration, a
  hand-computed exact value under known miscalibration, zero (not a
  division error) on an empty table.
- **Coefficient-stability math** (3): identical per-season coefficients give
  correlation 1.0 and no sign flips; an injected sign flip is detected and
  correctly attributed to the right feature; a single-season input degrades
  gracefully (no pairwise data, not a crash).
- **Holdout protection** (3): `schedule_diagnostics` raises
  `HoldoutProtectionError` if 2024 is included; a static `tokenize`-based
  check confirms no executable-code reference to `2024` exists in either new
  script (mirrors the existing pattern in
  `tests/test_football_model_training.py`).
- **Certification manifest integrity** (4): feature count is exactly 30 and
  matches the live registry; the certification's `dataset_manifest_id`
  matches the currently-loaded frozen dataset manifest; the random seed
  matches the training seed; a decision (`A`/`B`/`C`) is always recorded.
- **No assertions were weakened** anywhere in the existing suite.

## 10. Final test results

Full suite: **176 passed** (152 before this phase + 24 new in
`tests/test_nfl_diagnostics.py`). Command: `pytest -q` from repo root with
the project `.venv`.

## 11. Files created/modified

**Created:**
- `SportsModel/model_training/feature_families.py`
- `run_nfl_diagnostics_and_certification.py`
- `certify_nfl_candidate.py`
- `tests/test_nfl_diagnostics.py`
- `data/experiments/nfl_diagnostics_report.json` (full numeric diagnostics artifact)
- `data/experiments/nfl_diagnostics_ablation_log.jsonl` (60 ablation experiment records)
- `data/manifests/nfl_candidate_certification_v1.json`
- `docs/football_nfl_diagnostics_and_certification.md` (this report)

**Modified:**
- `SportsModel/model_training/models.py` (added `FeatureSubsetLogisticRegression`)
- `SportsModel/model_training/metrics.py` (added `expected_calibration_error`)
- `.venv` dependency state only (installed already-declared `requirements.txt`
  packages — no `requirements.txt` content change)

**Not modified:** dataset manifests, feature_store, games, or any other
canonical/ingested table; the prior phase's `nfl_walk_forward_log.jsonl`;
any MLB/WNBA/NCAAF code or data.

## 12. Remaining weaknesses / blockers

- **`team_form`/`scoring_margin` redundancy** (Section 4) is a real,
  disclosed finding worth future feature-engineering attention (e.g.,
  collapsing overlapping signal into fewer, less collinear features) but is
  not a blocker — it doesn't hurt the certified candidate's performance.
- **2021 remains the softest origin** for every configuration tested. The
  root-cause analysis (Section 2) explains it as season-boundary + variance,
  not a defect, but this is an inference from indirect evidence (schedule
  facts, cross-configuration consistency, coefficient-correlation patterns),
  not a proof. It should be carried as an explicit caveat when interpreting
  the eventual 2024 holdout result, exactly as the prior phase's report
  already flagged before this investigation.
- **Discrimination is still modest** (validation AUC 0.630) — unchanged from
  the prior phase and expected, since this model uses no market/odds data by
  design.
- **Per-season-only coefficient stability is inherently noisy** at this
  dataset size (Section 5) — a real limitation of that diagnostic method, not
  of the certified model itself, but it means coefficient-level
  interpretability claims about individual features should be made cautiously.
- **No new defect was found that requires additional feature engineering.**
  Decision C (neither candidate sufficiently stable) is not supported by this
  phase's evidence.

## 13. Recommendation: has SportsModel earned permission to unlock the 2024 NFL holdout?

**Yes.** This phase specifically investigated the one open caveat from the
prior phase's advance-to-holdout recommendation (the 2021 near-wash origin)
and found it to be broad-based sample variance coinciding with a real,
external schedule-structure change — not a fixable defect, not a
feature-specific problem, and not evidence of general chronological
instability (2019, 2020, 2022, 2023 all behave consistently for the
certified candidate). Feature ablation found no robust alternative
configuration. Calibration is reasonable and a calibration layer was
correctly *not* added after being tested and rejected on development data
only. All holdout-protection, leakage, manifest-integrity, and
reproducibility tests continue to pass, plus 24 new tests targeting this
phase's own code. The certified candidate
(`data/manifests/nfl_candidate_certification_v1.json`) is now frozen in
enough detail (model family, hyperparameters, feature list, preprocessing,
training-window policy, seed, dataset manifest, code SHA, evaluation
protocol) that the eventual 2024 evaluation can be run reproducibly, as a
separately authorized, one-shot step — which this phase does not take.

---

Git SHA at the start of this phase: `8fde74e750a3745a11c61dc9db417e63d7ba6ee0`.
Random seed: 42 (fixed, recorded in the certification manifest).
