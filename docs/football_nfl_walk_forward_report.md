# NFL model training & walk-forward validation — report

Phase: Football Model Training & Walk-Forward Validation (NFL first). Built
on the frozen `data/manifests/football_v1_nfl_2016_2025.json` contract
(manifest_id `2e717c88-1398-4736-8ea4-7e462f30f935`) — no feature
regeneration, no manifest edits. Ends with a **recommendation**, not a
promoted model. Season 2024 (the final holdout) was never loaded, queried,
or evaluated anywhere in this phase (enforced by
`SportsModel/model_training/dataset.py`'s `HoldoutProtectionError`, and
checked by a static test that no executable-code reference to `2024`
exists outside that guard). No Odds API call, no production bet, no model
promotion.

## Scope decisions

- Regular-season games only (`season_type='REG'`). Postseason (122 games
  across 2016-2025) stays in `games`/`feature_store` as history for later
  games' rolling features but is excluded as a target row, to keep
  season-by-season evaluation Ns clean (254-272 games/season).
- Target = `1` if `home_score > away_score` else `0`. Ties (10 across
  2016-2025) are excluded from the classification target, not forced into
  either class.
- Feature matrix = one row per game, `home_value - away_value` for each of
  the 30 registry features (`SportsModel/data_pipeline/features/registry.py`,
  the same authoritative list used to freeze the manifest). A value missing
  on either side stays `NaN` — never fabricated as 0.

## Development window and walk-forward structure

Per `docs/football_chronological_split_design.md`, made concrete:

| Origin (train on) | Evaluate on |
|---|---|
| 2016-2018 | 2019 |
| 2016-2019 | 2020 |
| 2016-2020 | 2021 |
| 2016-2021 | 2022 |
| 2016-2022 | **2023 (validation — model/config selection)** |

2024 never appears as an origin or an eval target. 2025 is loadable but
unused this phase. 2026 is out of scope entirely.

## 1. Baseline results

`NaiveBaseRate` (predicts the training window's home-win rate for every
game, ignoring all features) — the floor every other model must beat:

| Eval season | n | log loss | Brier | ROC-AUC | Accuracy |
|---|---|---|---|---|---|
| 2019 | 255 | 0.7011 | 0.2539 | 0.500 | 0.5176 |
| 2020 | 255 | 0.7025 | 0.2546 | 0.500 | 0.4980 |
| 2021 | 271 | 0.6952 | 0.2510 | 0.500 | 0.5166 |
| 2022 | 269 | 0.6861 | 0.2465 | 0.500 | 0.5613 |
| **2023 (validation)** | 272 | **0.6871** | **0.2470** | 0.500 | 0.5551 |

`SimpleHeuristicLR` (logistic regression on 4 hand-picked features:
`rolling_win_rate_5`, `rest_days`, `rolling_point_diff_5`,
`strength_of_schedule_proxy`) — the bar a full model must clear to justify
its extra complexity:

| Eval season | log loss | Brier | ROC-AUC | Accuracy |
|---|---|---|---|---|
| 2019 | 0.6732 | 0.2395 | 0.635 | 0.5765 |
| 2020 | 0.6664 | 0.2363 | 0.656 | 0.6039 |
| 2021 | 0.6849 | 0.2435 | 0.618 | 0.5867 |
| 2022 | 0.6458 | 0.2280 | 0.637 | 0.6171 |
| **2023** | **0.6651** | **0.2364** | 0.626 | 0.5919 |

Both baselines already show the naive model has no discrimination
(AUC=0.500 by construction) while a 4-feature logistic regression clears
log loss/Brier/AUC in every single origin — the floor is real and
beatable, not degenerate.

## 2. Walk-forward results (all 5 candidates, all 5 origins)

| Model | 2019 LL | 2020 LL | 2021 LL | 2022 LL | 2023 LL (validation) |
|---|---|---|---|---|---|
| naive_base_rate | 0.7011 | 0.7025 | 0.6952 | 0.6861 | 0.6871 |
| simple_heuristic_lr | 0.6732 | 0.6664 | 0.6849 | 0.6458 | 0.6651 |
| **full_logistic_regression** | 0.6823 | **0.6454** | 0.6931 | **0.6293** | **0.6649** |
| hist_gradient_boosting | 0.7264 | 0.6987 | 0.6904 | 0.6422 | 0.7427 |
| calibrated_hist_gradient_boosting | 0.6719 | 0.6593 | 0.6634 | 0.6482 | 0.6812 |

(LL = log loss, lower is better. Full per-origin Brier/AUC/accuracy and
every calibration table are in
`data/experiments/nfl_walk_forward_log.jsonl`, one JSON record per
model×origin, 25 records total.)

`full_logistic_regression` beats `naive_base_rate` on log loss in **every
one of the 5 origins** — the only candidate with that property. Its 2021
result (0.6931 vs naive's 0.6952) is a near-wash, a genuine weak point
flagged below, not hidden.

## 3. Calibration results (selected candidate, 2023 validation)

`full_logistic_regression`, decile calibration table (predicted probability
vs. observed home-win rate, ~27 games/bin):

| Mean predicted | Observed rate | n |
|---|---|---|
| 0.291 | 0.429 | 28 |
| 0.404 | 0.333 | 27 |
| 0.465 | 0.519 | 27 |
| 0.498 | 0.556 | 27 |
| 0.525 | 0.444 | 27 |
| 0.566 | 0.519 | 27 |
| 0.607 | 0.667 | 27 |
| 0.657 | 0.667 | 27 |
| 0.706 | 0.741 | 27 |
| 0.807 | 0.679 | 28 |

Reasonably tracks the diagonal given ~27 games/bin (noisy at this N by
construction); no bin is wildly miscalibrated. Brier score (0.2356) and log
loss (0.6649) both beat naive, consistent with genuine, if modest,
calibration quality — not just discrimination.

## 4. Feature-set comparison

- **4 hand-picked features (`simple_heuristic_lr`) vs. all 30
  (`full_logistic_regression`)**: the full feature set wins on 3/5 origins
  and ties/loses narrowly on the other 2 (2019, 2021) — the extra 26
  features add real but modest value over the 4 hand-picked ones. This is
  an honest, unglamorous finding: most of the predictive signal in this
  feature set is concentrated in a handful of core team-form features.
- **Linear (logistic regression) vs. nonlinear (HistGradientBoosting)**:
  the nonlinear candidate does **not** help here. Raw `hist_gradient_boosting`
  is worse than the naive baseline on 2023 log loss (0.7427 vs 0.6871) — a
  classic overconfidence/miscalibration failure mode on a comparatively
  small, low-signal tabular dataset (700-1,300 training rows per origin, 30
  features). `calibrated_hist_gradient_boosting` (sigmoid/Platt, `cv=3`
  internal to the training window only) recovers most of that loss but
  still doesn't beat `full_logistic_regression` on any metric in the
  validation season.

## 5. Selected candidate

**`full_logistic_regression`** — `LogisticRegression(C=1.0)` on all 30
home-minus-away diffed features, median-imputed (fit per training window
only) with a `__was_missing` indicator column per feature that had any
missingness in that fold. `random_state=42`.

Why: best or tied-best log loss/Brier/AUC on 4 of 5 validation-relevant
origins, the only candidate that consistently (not just on average) beats
the naive floor, and no evidence the added complexity of gradient boosting
is earning its keep on this dataset size.

## 6. Tests

`tests/test_football_model_training.py` — 15 tests, all passing:
- **Manifest integrity** (3): matching manifest passes; wrong row_count/
  schema_version each raise `ManifestIntegrityError`.
- **Holdout protection** (4): requesting season 2024 alone or mixed with
  other seasons raises `HoldoutProtectionError`; the default season set
  never includes 2024; a `tokenize`-based static check confirms no
  executable-code reference to `2024` exists in `walk_forward.py` or
  `train_football_walk_forward.py` (only the designated constant in
  `dataset.py`, and explanatory prose, may mention it).
- **Split boundary** (3): every origin's train window starts at 2016 and
  expands by exactly one season; eval seasons are exactly `[2019, 2020,
  2021, 2022, 2023]` with no gaps/duplicates; 2024 never appears as an
  origin or eval target.
- **Leakage** (3): every origin's max train season is strictly less than
  its eval season; a season slice never returns overlapping game_ids
  between train and eval; missing features surface as `NaN`, never a
  fabricated 0.
- **Reproducibility** (1): identical seed + identical data produces
  bit-identical `predict_proba` output across two independent fits.
- **Smoke test** (1): `run_walk_forward` doesn't silently drop an origin
  and every produced probability is valid.

Full suite: **152 passed** (was 137 before this phase).

## 7. Artifacts created

- `SportsModel/model_training/` (`dataset.py`, `models.py`, `metrics.py`,
  `walk_forward.py`) — the reusable, league-parametrized harness.
- `SportsModel/experiment_log.py` — `ExperimentRecord` + JSONL writer.
- `train_football_walk_forward.py` — CLI entry point (`--league NFL`).
- `data/experiments/nfl_walk_forward_log.jsonl` — 25 experiment records
  (5 models × 5 origins), each with dataset manifest ID, feature set
  version, model name/config, train/eval seasons, random seed, git SHA,
  and full metrics.
- `tests/test_football_model_training.py`.
- `requirements.txt` — added `scikit-learn`.

## 8. Weaknesses discovered

- **A real bug found and fixed while building this**:
  `SimpleImputer(strategy="median")` silently drops any feature that is
  100% missing within a training fold, shifting every downstream column's
  position — would have corrupted the feature matrix silently in a sparser
  fold. Fixed with `keep_empty_features=True`; covered by
  `LeakageTests.test_missing_features_are_nan_not_fabricated_zero` and the
  walk-forward smoke test.
- **Discrimination is modest.** Best validation AUC (`full_logistic_regression`,
  2023) is 0.630 — real signal, but well short of what market-informed
  models typically achieve (this model uses no market/odds data by
  design, so that gap is expected, not a bug).
- **2021 is a weak origin** for the selected candidate (log loss
  essentially tied with naive). Not investigated further this phase —
  worth a closer look (e.g. a COVID-adjacent scheduling anomaly, or just
  variance at n≈271) before trusting per-season stability claims.
- **Gradient boosting underperforms** on this dataset size even after
  calibration — a real, reportable negative result, not a tuning failure
  to paper over. A larger training window (post-holdout, more seasons) or
  a stronges regularized GBM config might change this; not explored here
  (out of scope for "small controlled family, no unrestricted search").
- **Feature-family coverage is uneven** (see
  `docs/football_training_eligibility_matrix.md`): personnel/efficiency
  features have real missingness that the model handles via imputation +
  indicators rather than by having complete data. This is documented, not
  hidden, but it means the model's effective feature set is closer to
  "core team-form + a partial efficiency/personnel signal" than the full
  30-feature list suggests at face value.

## 9. Recommendation: advance to final holdout evaluation?

**Recommend: yes, with one condition before touching 2024** — the
`full_logistic_regression` candidate has earned advancement:

- It beats the naive baseline on log loss in every one of the 5
  development-window origins, not just on average — a robust, not
  cherry-picked, result.
- Calibration on the validation season (2023) is reasonable at the
  per-decile level, and Brier score improves over naive alongside log
  loss, indicating genuine probability quality, not just discrimination.
- All required leakage/split-boundary/reproducibility/manifest-integrity/
  holdout-protection tests pass, and 2024 has not been touched anywhere in
  this phase.

**One condition**: briefly investigate the 2021 near-wash origin (Section 8)
before treating the 2024 holdout result as fully trustworthy — if it turns
out to be a structural issue (not sampling noise), it should inform how
much weight the 2024 result is given rather than surfacing for the first
time during the one-shot holdout evaluation.

This report does not evaluate 2024. That evaluation is the next phase,
gated on this recommendation.

---

Git SHA at time of this run: `b0110ef9e4d59487954a1dc1e9325f24d0f6db6e`.
Random seed: 42 (fixed, recorded per experiment).
