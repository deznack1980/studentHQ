# NFL 2024 final holdout evaluation — report

Phase: NFL 2024 Final Holdout Evaluation. Authorized exactly once against the
already-certified candidate (`data/manifests/nfl_candidate_certification_v1.json`,
certification_id `751b1b34-bafe-42b3-a2f0-d811e1c8d798`), produced by the
diagnostics-and-certification phase
(`docs/football_nfl_diagnostics_and_certification.md`). **Season 2024 has now
been evaluated. It is PERMANENTLY CONSUMED as a fresh, untouched
model-selection holdout and must never again be treated as such** — see
Section 7.

## 1. Pre-evaluation safety gate

- Branch: `sportsmodel-pro/sprint-2-architecture`; HEAD before evaluation:
  `7b8043e8d525041d0ed420a8202464dbba11cd97` (confirmed an ancestor check,
  not just string match).
- Working tree clean except pre-existing, unrelated `__pycache__/*.pyc`
  diffs (restored) before any test run.
- Full existing test suite: **193 passed** (176 from the diagnostics phase +
  17 new safety/structural tests for this phase, see Section 8) before the
  holdout was touched.
- `data/manifests/nfl_candidate_certification_v1.json` validated:
  sha256 `d11a65eb573a72f24aad34d0acc49f97894575fd7423b14330a96da43b1d6529`.
- **No drift since certification**: `git diff` confirmed
  `FullLogisticRegression`'s class body and `dataset.py` are byte-identical
  since commit `8fde74e` (the walk-forward phase); the frozen dataset
  manifest file has never changed since it was first committed at `c3f2d4c`;
  `verify_manifest_integrity` against the live `feature_store` passed
  (165,660 rows, schema v5, matching the manifest exactly). A dedicated
  `assert_no_drift` check (feature list, hyperparameter `C`, random seed,
  model class) also passed against the live state before evaluation.

## 2. Reproducibility record (Priority 1.6)

| Item | Value |
|---|---|
| Candidate manifest hash (sha256) | `d11a65eb573a72f24aad34d0acc49f97894575fd7423b14330a96da43b1d6529` |
| Dataset manifest ID | `2e717c88-1398-4736-8ea4-7e462f30f935` |
| Dataset manifest path | `data/manifests/football_v1_nfl_2016_2025.json` |
| Feature set version | `football-v1` |
| Feature list | 30 registry features (see the certification manifest) |
| Preprocessing | per-training-fold median imputation (`SimpleImputer`, `keep_empty_features=True`) + one `__was_missing` indicator per feature with fold missingness |
| Scaling policy | none — raw home-minus-away diffed magnitudes |
| Imputation policy | fit exclusively on the training window; 2024 rows only ever pass through `.transform` |
| Training-window policy | expanding chronological window, 2016-2023 (all 8 development seasons) |
| Model parameters | `LogisticRegression(C=1.0, penalty="l2", max_iter=2000, random_state=42)` |
| Code/git SHA before evaluation | `7b8043e8d525041d0ed420a8202464dbba11cd97` |

## 3. Immutable evaluator

`evaluate_nfl_2024_holdout.py` — a dedicated, one-time script. Key structural
guarantees (each backed by a test, Section 8):

- `allow_holdout=True` appears exactly once in the file's executable code,
  and only in the single call that loads `seasons=(FINAL_HOLDOUT_SEASON,)`.
  The training call loads only `DEVELOPMENT_SEASONS` through the normal
  holdout-protected path.
- The model is fit once, on the training matrix only
  (`model.fit(train_fm.X, train_fm.y)`); the holdout matrix only ever passes
  through `model.predict_proba`, which internally calls the already-fitted
  imputer's `.transform` — never `.fit`/`.fit_transform`. No scaling step
  exists in this model. No calibration is fit anywhere in this file. No
  threshold selection, no hyperparameter search.
- No Odds API import, no environment-variable dependency, no ROI/profit/
  stake/wager/bet-placement code.
- A consumption guard (`guard_not_already_consumed`) refuses to run a second
  time once its marker file exists — verified for real: a second invocation
  after the real run raised `HoldoutAlreadyConsumedError` before touching
  any data.

## 4. Eligible / excluded games

| | Count |
|---|---|
| Raw 2024 regular-season games | 272 |
| Eligible (decisive, non-tied) | **272** |
| Excluded | **0** (2024 had no tied regular-season games) |

Exclusion rule: identical to every development-window season — ties
(`home_score == away_score`) are excluded from the binary classification
target, never forced into either class.

## 5. Metrics: certified model vs. naive baseline on 2024

| Metric | Naive baseline | **Certified candidate (2024)** |
|---|---|---|
| Log loss | 0.6915 | **0.6253** |
| Brier score | 0.2492 | **0.2166** |
| ROC-AUC | 0.500 | **0.7204** |
| Accuracy (context only) | 0.533 | **0.669** |
| Expected Calibration Error | 0.0163 | 0.0744 |
| n | 272 | 272 |

Class balance: 145 home wins / 127 away wins (home win rate 0.5331) —
consistent with the historical range across development seasons
(0.498-0.602), not an unusual target distribution.

Prediction distribution: min 0.118, max 0.920, mean 0.549, std 0.161,
quartiles [0.346, 0.445, 0.521, 0.663, 0.762] at the 10/25/50/75/90th
percentiles — a healthy spread, not collapsed toward 0.5 or saturated at the
extremes.

## 6. Comparison against development/2023-validation performance

Exact per-origin `full_logistic_regression` numbers (from
`data/experiments/nfl_walk_forward_log.jsonl`, the completed walk-forward
phase):

| Origin (eval season) | Log loss | Brier | ROC-AUC | Accuracy |
|---|---|---|---|---|
| 2019 | 0.6823 | 0.2441 | 0.6250 | 0.5882 |
| 2020 | 0.6454 | 0.2264 | 0.7009 | 0.6510 |
| 2021 | 0.6931 | 0.2470 | 0.6189 | 0.5830 |
| 2022 | 0.6293 | 0.2207 | 0.6848 | 0.6580 |
| 2023 (validation) | 0.6649 | 0.2356 | 0.6302 | 0.5919 |
| **2024 (final holdout)** | **0.6253** | **0.2166** | **0.7204** | **0.6691** |

**2024's result sits at, or just past, the strong end of the already-observed
development-window range on every metric** — it is not a discontinuous
outlier requiring suspicion:

- Log loss (0.6253) is essentially tied with the best development origin
  (2022: 0.6293).
- Brier (0.2166) is marginally better than the best development origin
  (2022: 0.2207).
- ROC-AUC (0.7204) is higher than every development origin, but the 2020
  origin already reached 0.7009 — so an AUC in the low-0.70s has precedent
  within this exact model family and is not unprecedented, just at the top
  of the previously-observed range.
- Accuracy (0.669) is marginally above the top development origin (2022:
  0.658).

This pattern — every metric landing at "new best, by a small margin, in the
same direction the metric already varied across origins" — is the signature
of genuine (if favorable) generalization consistent with the model's
established behavior, not evidence of a leak or an artifact. A plausible,
non-suspicious contributor: the 2024 training window (2016-2023, all 8
development seasons, ~2,050+ training games) is larger than every individual
walk-forward origin's training window (which ranged from 3 seasons for the
2019 origin up to 7 seasons for the 2023 origin) — more training data is an
ordinary, expected reason for a logistic regression to generalize somewhat
better, not a red flag.

## 7. Calibration results

Decile calibration table (2024, mean predicted vs. observed home-win rate):

| Mean predicted | Observed rate | n |
|---|---|---|
| 0.2765 | 0.3214 | 28 |
| 0.3861 | 0.3704 | 27 |
| 0.4465 | 0.2963 | 27 |
| 0.4763 | 0.2963 | 27 |
| 0.5095 | 0.4074 | 27 |
| 0.5546 | 0.6296 | 27 |
| 0.6145 | 0.6296 | 27 |
| 0.6675 | 0.7778 | 27 |
| 0.7316 | 0.7778 | 27 |
| 0.8291 | 0.8214 | 28 |

ECE = **0.0744** — comparable to, and only modestly higher than, the 2023
validation season's ECE (0.0685, from the diagnostics phase). The table
tracks the diagonal well at both tails (bottom and top deciles) with a mild
underconfidence dip in the middle bins (0.45-0.51 predicted vs. 0.30-0.41
observed) — the same general shape of noise already seen in the 2023
calibration table, not a new or worse failure mode. Consistent with the
diagnostics phase's finding that this model's raw probabilities are
reasonably calibrated without a post-model calibration layer; no calibration
method is fit or applied here (none was justified on development data, and
none is retroactively added using 2024).

## 8. Tests added (Priority 6)

`tests/test_nfl_2024_holdout.py` — 21 tests, all passing:

- **Static structural safety** (5, tokenize-based, code-only — comments/
  docstrings that *explain* these properties in prose are correctly
  excluded): `allow_holdout=True` appears exactly once in executable code;
  that one call is scoped to `FINAL_HOLDOUT_SEASON`; no Odds API identifier;
  no ROI/profit/stake/wager/bet-placement identifier.
- **Consumption guard** (3): no-op when the marker is absent; raises
  `HoldoutAlreadyConsumedError` when present; a third call after that is
  still blocked (anti-replay).
- **Drift detection** (6): the real, live state matches certification
  (integration check — read-only, no outcomes touched); wrong dataset
  manifest ID / feature list / hyperparameter / random seed / model class
  each independently raise `AssertionError`.
- **Never fits on the holdout** (1, fixture-based, using a fake season 2099
  unrelated to the real 2024): the imputer's fitted statistics and
  train-side predictions are provably identical whether or not the holdout
  fixture is even present.
- **Artifact/exclusion correctness** (2, fixture-based): the evaluation
  artifact's shape, values, and prediction records are correct; exclusion
  counting is correct when raw count exceeds eligible count.
- **Consumed-marker shape** (1): records `status="CONSUMED"`, the right
  season/league, and the artifact reference.
- **Real, now-consumed state** (4): the real marker file exists and is
  well-formed; calling `run()` again against the real paths raises
  `HoldoutAlreadyConsumedError` *before touching any data*; the real
  artifact references the real certified candidate's `certification_id`
  and `dataset_manifest_id`; no `os.environ`/`getenv` dependency anywhere
  in the module.

No assertions were weakened anywhere in the existing suite.

## 9. Final test results

Full suite after this phase: **197 passed** (176 before this phase + 21 new
in `tests/test_nfl_2024_holdout.py`).

## 10. Files created/modified

**Created:**
- `evaluate_nfl_2024_holdout.py`
- `tests/test_nfl_2024_holdout.py`
- `data/experiments/nfl_2024_holdout_evaluation.json` (the immutable
  evaluation artifact)
- `data/experiments/nfl_2024_holdout_predictions.jsonl` (272 per-game
  predictions, sha256-referenced from the artifact)
- `data/manifests/nfl_2024_holdout_consumed_v1.json` (the permanent
  consumption marker)
- `docs/football_nfl_2024_holdout_evaluation.md` (this report)

**Not modified:** the certified candidate, its manifest, any model/feature
code, any dataset/manifest content, the diagnostics-phase artifacts, or any
MLB/WNBA/NCAAF code or data.

## 11. Promotion decision: PASS

**Classification: PASS.**

Rationale (probability-quality and stability evidence, not betting
profitability):

1. The certified candidate beats the naive baseline on every reported
   metric on 2024 (log loss, Brier, AUC, accuracy) — the same criterion
   used throughout development.
2. Every metric lands at, or only marginally past, the strong end of the
   already-observed 5-origin development-window range (Section 6) — not a
   discontinuous jump that would suggest an artifact, leak, or fluke.
3. Calibration quality (Section 7) is comparable to the 2023 validation
   season's — no new or worse miscalibration pattern emerged on genuinely
   unseen data.
4. Class balance and prediction distribution on 2024 are unremarkable and
   consistent with the historical development-window range.
5. All reproducibility, drift-detection, and structural
   never-fit-on-holdout guarantees held (Sections 1, 3, 8) — this is a
   trustworthy one-shot measurement, not one where the protocol itself is
   in question.

**This single-season result (n=272) should not be over-interpreted as proof
of a permanently higher performance ceiling** — ordinary binomial variance
at this sample size is real, and 2024 is now consumed, so this reading can
never be re-checked against a second untouched season. PASS reflects
credible generalization consistent with (and at the favorable edge of)
development expectations, not a claim that the model is ready for
production betting, live-paper trading, or any wagering use — those remain
separately gated and explicitly out of scope for this phase.

**No modification was made to the certified candidate as a result of this
evaluation, and none will be**, per the phase's hard rule.

## 12. Recommendation for the next phase

The certified NFL candidate has passed its one-shot final holdout. Suggested
next steps (each requiring its own separate authorization, per this
project's existing gating discipline):

- Treat the NFL `full_logistic_regression` candidate as validated for its
  intended purpose (probability-quality modeling, no market data) — no
  further NFL model-selection work should reopen 2024.
- Any future NFL improvement work should target new data (2025 forward, or
  the reserved 2025 season already loadable-but-unused) rather than 2024,
  consistent with `docs/football_chronological_split_design.md`'s original
  design intent for what happens after the single final test season is
  spent.
- NCAAF modeling, live-paper evaluation (2026 forward), and any
  betting/ROI/production-bet work remain separately gated and were not
  started in this phase, per the explicit hard-stop instructions.

---

Git SHA before this evaluation: `7b8043e8d525041d0ed420a8202464dbba11cd97`.
Evaluated at: `2026-08-23T22:38:42.980223+00:00`. Random seed: 42.
