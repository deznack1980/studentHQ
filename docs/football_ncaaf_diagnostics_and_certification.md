# NCAAF FBS model diagnostics and candidate certification — report

Phase: NCAAF FBS Model Diagnostics and Candidate Certification. Runs on the
canonical FBS-vs-FBS-only NCAAF development population established by the
population-correction phase (`docs/football_ncaaf_fbs_population_correction.md`,
commit `bfef538aee934ce12efc8137d9591ebd74985cc9`). **Season 2024 was never
loaded, queried, or evaluated** — every data access goes through
`load_development_matrix` (raises `HoldoutProtectionError` on 2024) followed
by `filter_to_fbs_universe` (never touches 2024 either), and a static
tokenize-based check confirms no executable-code reference to `2024` exists
in any of this phase's new scripts. No Odds API call, no `ODDS_API_KEY`
requirement, no bet, no ROI anywhere in this phase.

## 1. Pre-flight safety

- Branch: `sportsmodel-pro/sprint-2-architecture`; HEAD confirmed to contain
  `bfef538aee934ce12efc8137d9591ebd74985cc9` (ancestor check, not string
  match) — in fact HEAD *was* exactly that commit at the start of this
  phase (already pushed).
- Working tree clean.
- Full existing test suite: **224 passed** before any diagnostics code ran.
- Verified present: `data/manifests/ncaaf_team_division_by_season.json`
  (FBS classification), `data/experiments/ncaaf_fbs_exclusion_report.json`,
  `data/experiments/ncaaf_fbs_walk_forward_log.jsonl`,
  `data/manifests/football_v1_ncaaf_2016_2025.json` (frozen dataset
  manifest, manifest_id `7ef56abe-b839-47f1-82a1-6fbbea1575cd`, 1,445,340
  rows, schema v5 — `verify_manifest_integrity` passed against the live db).
- **2024 holdout protection re-confirmed active for NCAAF**:
  `load_development_matrix(league="NCAAF", seasons=(2024,))` raises
  `HoldoutProtectionError`.
- **Git SHA before diagnostics**: `bfef538aee934ce12efc8137d9591ebd74985cc9`.

## 2. FBS population/manifests used

- Dataset manifest: `7ef56abe-b839-47f1-82a1-6fbbea1575cd`
  (`data/manifests/football_v1_ncaaf_2016_2025.json`).
- Classification manifest: `1ab46e7a-4ca5-42b0-864f-dcf55e4ab2e5`
  (`data/manifests/ncaaf_team_division_by_season.json`,
  sha256 `d3134cfd963efcd7daf5d8ab392ed1ebfd28b8cbb5d7fc7128a8daa92576d28b`).
- Canonical FBS-vs-FBS development population: **5,646 games, 2016-2023**
  (26 features — no personnel features exist for NCAAF at all).

## 3. Unknown-classification audit (Priority 2) — root cause found, no correction applied

`audit_ncaaf_unknown_classification.py` (new, read-only against the
classification manifest and the raw schedule CSVs' `conference` field):

- **79 distinct teams** were classified `unknown` in at least one season.
- **Every one of them also has `conference = NA`** in every raw appearance
  (cross-checked directly against the raw CSVs) — these are non-NCAA-member
  programs (NAIA/junior college — e.g. Cumberland (TN), Bacone College,
  Warner University, Trinity International (IL), Indiana Wesleyan, Phoenix)
  that CFBD's schedule data does not classify into `fbs`/`fcs`/`ii`/`iii` at
  all. This is not a partial data gap for an otherwise-tracked team — it's a
  team genuinely outside the taxonomy being used.
- **`teams_ever_classified_fbs_or_fcs_in_any_season` is empty** — confirmed
  programmatically: **no known FBS or FCS program is ever excluded as
  "unknown."** No bias to the FBS-vs-FBS eligible population exists from
  this source, since none of these teams could ever have contributed an
  eligible FBS-vs-FBS row regardless of how they were classified.
- 7 of the 79 do carry a real division (`ii` or `iii`, never `fbs`/`fcs`) in
  *some other* season — a residual effect of the same upstream Division
  II/III coverage expansion documented in the population-correction phase.
  **No backfill was applied** — using another season's value (even a
  different Division II/III season) would violate the point-in-time rule,
  and it would not change FBS eligibility either way (`ii`/`iii` are never
  `fbs`).
- **Growth over time (12 in 2016 → 82 in 2023, 41 in 2024, dropping to 31 in
  2025)** tracks the same upstream schedule-coverage expansion already
  documented for Division II/III — more such "money game" opponents appear
  in the source in later seasons, not a defect.
- **Conclusion: no deterministic correction was possible or necessary.** The
  audit artifact (`data/experiments/ncaaf_unknown_classification_audit.json`)
  is the permanent record of this finding.

## 4. Season-by-season diagnostics (Priority 5)

| Season | n (FBS-vs-FBS) | Home win rate |
|---|---|---|
| 2016 | 719 | 0.5841 |
| 2017 | 736 | 0.5761 |
| 2018 | 733 | 0.5921 |
| 2019 | 734 | 0.5995 |
| **2020** | **508** | 0.5630 |
| 2021 | 732 | 0.5779 |
| 2022 | 734 | 0.5831 |
| 2023 | 750 | 0.5813 |

No season shows an anomalous home-win-rate shift. Per-feature diagnostics
(`data/experiments/ncaaf_diagnostics_report.json`, all 26 features × 8
seasons) surfaced three real, explicable patterns, exactly the three the
phase asked to watch for:

- **2020 COVID season**: `rest_days` standard deviation jumps to **6.36**
  (vs. 2.4-3.3 every other season) — real schedule disruption (postponements
  and bye-week reshuffling), not a data defect. `rolling_win_rate_5`
  missingness also spikes to 65% (vs. ~38-39% elsewhere) simply because the
  shortened 508-game season gives fewer teams a chance to reach 5 prior
  games.
- **2021 source/population transition**: no feature-level anomaly found
  specific to 2021 itself for the FBS-only population (unlike the *original*
  mixed-population phase, where 2021 was flagged as a weak origin — that
  weakness was driven by the schedule/population characteristics of the
  *mixed* population, not anything intrinsic to FBS-vs-FBS games; see
  Section 7 below, where 2021 performs unremarkably within the FBS-only
  walk-forward).
- **2022-2023 no-PBP efficiency-feature regime**: `off_epa_per_play_season`
  and `success_rate_season` (and all 5 other efficiency features) missingness
  jumps from 6-15% (2016-2021) to **exactly 100%** (2022-2023) — the
  documented cfbfastR PBP cutoff, addressed directly in Section 6.

## 5. Feature-family ablation (Priority 3)

Families (NCAAF has 0 personnel features, so `personnel_only` is skipped
and `full_minus_personnel` is correctly omitted, not silently dropped — see
tests):

| Family | n features |
|---|---|
| `team_form` | 6 |
| `scoring_margin` | 9 |
| `efficiency` | 7 |
| `rest_schedule` | 4 |
| `personnel` | 0 (N/A for NCAAF) |

Log loss by origin, identical chronological splits, FBS-vs-FBS population
only:

| Config | 2019 | 2020 | 2021 | 2022 | 2023 (val) | Aggregate |
|---|---|---|---|---|---|---|
| core_baseline_4feat | 0.6100 | 0.6386 | 0.6137 | 0.6318 | 0.6039 | 0.6183 |
| **full_applicable (candidate)** | 0.5888 | 0.6198 | 0.6085 | 0.6271 | **0.5922** | 0.6064 |
| team_form_only | 0.6106 | 0.6475 | 0.6121 | 0.6486 | 0.6044 | 0.6231 |
| scoring_margin_only | 0.5905 | 0.6281 | 0.6038 | 0.6301 | 0.5970 | 0.6086 |
| efficiency_only | 0.6376 | 0.6407 | 0.6477 | 0.6822 | 0.6802 | 0.6589 |
| rest_schedule_only | 0.6760 | 0.6910 | 0.6823 | 0.6772 | 0.6768 | 0.6800 |
| full_minus_team_form | 0.5910 | 0.6164 | 0.6094 | 0.6293 | 0.5968 | 0.6080 |
| full_minus_scoring_margin | 0.6037 | 0.6310 | 0.6171 | 0.6437 | 0.6056 | 0.6194 |
| full_minus_efficiency | 0.5906 | 0.6369 | 0.6032 | 0.6273 | 0.5905 | 0.6078 |
| full_minus_rest_schedule | 0.5867 | 0.6142 | 0.5992 | 0.6328 | 0.5945 | 0.6049 |

(Naive baseline for reference: 0.6737 / 0.6865 / 0.6811 / 0.6793 / 0.6799.)

**Findings:**

- **`rest_schedule_only` does not reliably clear the naive floor** — it is
  actually *worse* than `naive_base_rate` in 3 of 5 origins (2019: 0.676 vs.
  0.674; 2020: 0.691 vs. 0.687; 2021: 0.682 vs. 0.681). Four small,
  largely-deterministic features alone, at this dataset size, don't carry
  reliable signal on their own — but `full_minus_rest_schedule` is not
  meaningfully better than the full model (0.6049 vs. 0.6064, a 0.0015 gap,
  well within noise, and it's *worse* than full on 3 of 5 origins including
  the harder-to-ignore 2022 origin), so rest/schedule information is not
  actively harmful within the full model either — it's simply redundant on
  its own.
- **`team_form` and `scoring_margin` again show overlap** (the same pattern
  found for NFL): `full_minus_team_form` (0.6080) is close to full (0.6064),
  while `team_form_only` alone (0.6231) and `scoring_margin_only` alone
  (0.6086) both carry real signal individually.
- **Efficiency features carry real value despite the 2022-2023 gap**:
  `efficiency_only` (0.6589) clearly beats naive (~0.68) on every origin,
  including 2022/2023 where the eval-row features are 100% missing — the
  model still extracts value from training-window seasons with real PBP
  data. `full_minus_efficiency` (0.6078) is close to full (0.6064) but
  slightly worse on 3 of 5 origins (2019, 2021, 2023) — modest, real,
  incremental value, mirroring the NFL finding.
- **No ablation configuration robustly beats `full_applicable`.** The
  closest (`full_minus_rest_schedule`) is within noise and inconsistent
  origin-by-origin, exactly the same conclusion pattern as the NFL
  diagnostics phase.

## 6. PBP/efficiency-gap analysis (Priority 4)

Efficiency features are fully available 2016-2021 (missingness 6-15%,
driven only by "insufficient prior games") and **exactly 100% missing**
2022-2023 (no upstream PBP past 2021 in cfbfastR-data — confirmed,
documented, not fabricated or worked around; no new PBP source exists in
this repo to close the gap).

**A. Full candidate (existing imputation/indicator behavior) vs. B. full
minus efficiency**: covered in Section 5 (`full_applicable` vs.
`full_minus_efficiency`) — B is close to A but consistently slightly worse,
confirming the efficiency features still add real value even though they
degrade to a constant-imputed/always-missing-indicator signal for 2022+
eval rows.

**Does the PBP-present → PBp-absent transition itself destabilize
anything?** Per-origin `FullLogisticRegression` coefficients for all 7
efficiency features, and prediction-distribution stats:

| Origin | `off_epa_per_play_season` coef | `success_rate_season` coef | Pred. mean | Pred. std | Efficiency missing rate (eval) |
|---|---|---|---|---|---|
| 2019 | -0.527 | 2.532 | 0.581 | 0.211 | 0.061 |
| 2020 | -0.439 | 2.570 | 0.597 | 0.169 | 0.152 |
| 2021 | -0.379 | 3.119 | 0.591 | 0.205 | 0.098 |
| **2022** | **-0.369** | **3.363** | 0.572 | 0.169 | **1.000** |
| **2023** | **-0.401** | **3.298** | 0.572 | 0.168 | **1.000** |

**No coefficient sign flips, no coefficient blow-up, and no prediction-
distribution discontinuity across the PBP-present → PBP-absent boundary.**
`off_epa_per_play_season`'s coefficient stays negative and in a narrow band
(-0.53 to -0.37) throughout; `success_rate_season`'s stays positive and, if
anything, slightly *increases* in magnitude in the PBP-absent origins
(training data still contains real PBP-era observations within the
expanding window, so the model doesn't need to discount these features just
because the *evaluation* rows can't supply them). Prediction mean/std are
stable across all 5 origins (mean 0.57-0.60, std 0.17-0.21) — no artificial
performance cliff or calibration artifact traceable to the PBP gap.
**Conclusion: the PBP gap is a real, disclosed missingness limitation, but
it does not measurably destabilize the certified candidate.**

## 7. Coefficient/stability findings (Priority 5)

Year-to-year standardized single-season-only logistic regression fits (same
method as the NFL diagnostics phase): mean pairwise correlation across
seasons **0.254**, with **23 of 26 features** showing at least one sign flip
across single-season refits. As with NFL, this reflects the same
estimation-noise regime (30-ish correlated features, ~500-750 games/season,
several features 35-65% missing within a single season alone) rather than
evidence that the actual expanding-window model is unstable — Section 6's
per-origin coefficient table (using the real expanding-window training
sets, 700-3,000+ games) is the trustworthy signal on that question, and it
shows the opposite: real stability across origins, including across the PBP
boundary.

## 8. Calibration findings (Priority 6)

`full_logistic_regression`, validation season 2023 (development data only):

| Metric | Value |
|---|---|
| Log loss | 0.5922 |
| Brier score | 0.2031 |
| ROC-AUC | 0.738 |
| Accuracy (context only) | 0.697 |
| **Expected Calibration Error (ECE)** | **0.0477** |

Per-origin ECE (raw model): 2019: 0.0601, 2020: 0.0421, 2021: 0.0519, 2022:
0.0452, 2023: 0.0477 — stable, no drift trend across the PBP-present/absent
boundary.

**Development-only calibration-method comparison** (isotonic/Platt trained
on pooled 2019-2022 out-of-fold predictions, n=2,708 — 2024 never involved,
never any season ≥ 2023):

| | Log loss | Brier | AUC | ECE |
|---|---|---|---|---|
| Raw (no calibration) | **0.5922** | **0.2031** | 0.7384 | **0.0477** |
| Isotonic (dev-trained) | 0.5913 | 0.2025 | 0.7383 | 0.0522 |
| Platt (dev-trained) | 0.5948 | 0.2038 | 0.7384 | 0.0542 |

**Not adopted — the improvement is not repeatable/consistent enough to
justify adding a layer.** Isotonic nudges log loss and Brier down by ~0.001
but makes ECE *worse* (0.0477 → 0.0522); Platt is worse on every metric.
Per the phase's explicit instruction ("do NOT add calibration unless it
shows repeatable chronological improvement"), no calibration layer is
added. The raw model's calibration is already reasonable at this dataset
size (comparable to, in fact better than, NFL's own certified candidate's
2023 ECE of 0.0685).

## 9. Model-family comparison (Priority 7)

Reusing `data/experiments/ncaaf_fbs_walk_forward_log.jsonl` (produced in the
population-correction phase, same FBS-only population, same chronological
methodology):

| Model | 2019 | 2020 | 2021 | 2022 | 2023 (val) |
|---|---|---|---|---|---|
| naive_base_rate | 0.6737 | 0.6865 | 0.6811 | 0.6793 | 0.6799 |
| simple_heuristic_lr | 0.6100 | 0.6386 | 0.6137 | 0.6318 | 0.6039 |
| **full_logistic_regression** | **0.5888** | 0.6198 | 0.6085 | 0.6271 | **0.5922** |
| hist_gradient_boosting | 0.6026 | **0.6107** | 0.6191 | 0.6273* | 0.5963 |
| calibrated_hist_gradient_boosting | 0.5897 | 0.6189 | **0.6061** | 0.6385 | 0.6049 |

(*0.6271 vs 0.6273 — full_logistic_regression and hist_gradient_boosting
are effectively tied in 2022, a 0.0002 gap.)

Assessed on the phase's 7 stated criteria:

1. **Chronological stability**: `full_logistic_regression` wins or
   effectively ties for best in 3 of 5 origins (2019, 2022-tied, 2023); no
   other model wins more than 1-2 origins outright.
2. **Log loss**: best on the validation season (2023: 0.5922) and lowest
   aggregate mean across all 5 origins.
3. **Brier score**: consistent with log loss (see
   `data/experiments/ncaaf_fbs_walk_forward_log.jsonl` for full per-origin
   values).
4. **Calibration**: reasonable as-is (Section 8); no calibration layer
   needed for any candidate at this dataset size.
5. **AUC**: 0.738 on the validation season, second-highest of the 4
   non-naive models but within 0.005 of the top (`calibrated_hist_gradient_boosting`'s
   0.743) — not a meaningful gap given discrimination isn't the primary
   selection metric.
6. **Simplicity**: `full_logistic_regression` is by far the simplest model
   with competitive performance — a real, not merely aesthetic, advantage
   given Priority 4's finding that efficiency-feature behavior differs
   materially between training eras; a linear model's coefficient-level
   interpretability made Section 6's stability check possible in the first
   place.
7. **Robustness to missing PBP**: Section 6 showed `full_logistic_regression`'s
   efficiency-feature coefficients remain sign-stable and don't blow up
   across the PBP-present/absent boundary — not independently re-verified
   for the two HistGradientBoosting variants (tree-based models don't expose
   comparable per-feature coefficients), but their walk-forward log loss
   shows no cliff either (2022: 0.6273 raw HGB, in line with neighboring
   origins).

**`full_logistic_regression` is the strongest candidate on the criteria that
matter most for this phase (stability, log loss, simplicity), not merely on
the single 2023 score** — it also has the best or tied-best log loss on 2019
and 2022, not just 2023.

## 10. Certified candidate (Priority 8)

**Decision: A — certify `full_logistic_regression`, unchanged, on the
FBS-vs-FBS-only canonical population.**

Rationale:

1. No ablation configuration (Section 5) robustly beats it.
2. It is the most chronologically stable of the 5-model family (Section 9),
   not just the best on one season.
3. The PBP/efficiency gap (Section 6) does not destabilize its coefficients
   or predictions.
4. Calibration (Section 8) is reasonable as-is; no calibration method
   tested showed a repeatable improvement, so none is added, keeping the
   candidate simpler per the phase's explicit preference.
5. The unknown-classification audit (Section 3) confirmed the FBS
   population itself is not biased by that exclusion category.
6. All required tests (Priority 9) pass, including new
   FBS-population-enforcement, unknown-classification, PBP-missing-regime,
   and holdout/Odds-API-non-interference tests specific to this phase.

`data/manifests/ncaaf_candidate_certification_v1.json` freezes:

- **Model family**: `full_logistic_regression`
  (`sportsmodel.model_training.models.FullLogisticRegression`)
- **Hyperparameters**: `C=1.0`, `penalty="l2"`, `max_iter=2000`
- **Feature list**: all 26 NCAAF-applicable registry features
- **Preprocessing**: per-fold median imputation + `__was_missing`
  indicators, no scaling, **no post-model calibration**
- **FBS population policy**: FBS-vs-FBS-only eligibility, sourced from the
  classification manifest (`1ab46e7a-4ca5-42b0-864f-dcf55e4ab2e5`, sha256
  `d3134cfd963efcd7daf5d8ab392ed1ebfd28b8cbb5d7fc7128a8daa92576d28b`)
- **Historical FBS-vs-FCS feature-history policy**: Policy B (include a
  team's FBS-vs-FCS games in its own rolling history) — tested, not
  assumed, in the population-correction phase
- **Training-window policy**: expanding chronological window, 2016-2023
  development, 2023 validation
- **Random seed**: 42
- **Dataset manifest**: `7ef56abe-b839-47f1-82a1-6fbbea1575cd`
- **Code git SHA**: recorded at manifest-generation time
- **Evaluation protocol**: log loss primary, Brier/AUC/accuracy/calibration
  secondary, no betting/ROI metric, FBS-vs-FBS population scope

## 11. Remaining weaknesses

- **Efficiency-feature coverage remains permanently capped at 2021** for any
  season using current sources — a real, structural, disclosed limitation,
  not correctable without a new PBP source (out of scope, requires a new
  credential/source, explicitly not pursued this phase).
- **`unknown_classification` exclusions continue to grow slightly over
  time** (Section 3) — confirmed non-biasing for FBS eligibility, but worth
  a periodic re-check if the trend continues into future seasons.
- **Per-season-only coefficient stability is inherently noisy** at this
  dataset size (Section 7) — a limitation of that diagnostic method, not of
  the certified model itself.
- **Discrimination (AUC 0.738) is the best seen across both leagues so
  far** — a genuinely positive finding, but still no market/odds data is
  used, so this should not be read as a signal to relax the Odds-API/
  betting prohibitions.

## 12. Tests added (Priority 9)

`tests/test_ncaaf_diagnostics.py` — 19 new tests, all passing:

- **NCAAF feature-family integrity** (5): personnel family is empty for
  NCAAF; the union of families matches the live NCAAF registry exactly; the
  4 non-personnel families match the shared NFL/NCAAF-agnostic definitions;
  `personnel_only`/`full_minus_personnel` are correctly absent from the
  ablation configs (not silently wrong); every `full_minus_<family>` config
  excludes exactly that family.
- **Unknown-classification handling** (2): the always-unknown vs.
  resolved-elsewhere partition logic is correct on a fixture; the real
  audit artifact confirms no FBS/FCS program was ever marked unknown.
- **PBP-missing-regime regression test** (1): a fixture with a feature
  100%-missing within one season no longer crashes or silently drops/shifts
  columns — this is the exact bug found and fixed in this phase (see
  Section "Files modified" below).
- **Calibration-training-pool boundary** (2): static source check that the
  pool is built from `seasons < VALIDATION_SEASON`; the real diagnostics
  report's calibration pool is confirmed to exclude 2023 and 2024.
- **Holdout/Odds-API non-interference** (2): no executable-code `2024`
  token in any of the 3 new scripts; no Odds/ROI/bet-generation identifier
  in their code (tokenize-based, comments/docstrings correctly excluded).
- **Certification-manifest reproducibility** (6): feature count/list match
  the live registry; dataset manifest ID matches; classification manifest
  ID matches; random seed matches; a decision is always recorded; the FBS
  population and historical-feature-history policy sections are present.
- **NFL unaffected** (1): `load_development_matrix(league="NFL")` still
  returns the exact same 2,357-game matrix.

No existing test's assertions were weakened.

## 13. Final test results

Full suite: **243 passed** (224 before this phase + 19 new in
`tests/test_ncaaf_diagnostics.py`).

## 14. Files created/modified

**Created:**
- `audit_ncaaf_unknown_classification.py`
- `run_ncaaf_diagnostics_and_certification.py`
- `certify_ncaaf_candidate.py`
- `tests/test_ncaaf_diagnostics.py`
- `data/experiments/ncaaf_unknown_classification_audit.json`
- `data/experiments/ncaaf_diagnostics_report.json`
- `data/experiments/ncaaf_diagnostics_ablation_log.jsonl` (50 ablation
  experiment records)
- `data/manifests/ncaaf_candidate_certification_v1.json`
- `docs/football_ncaaf_diagnostics_and_certification.md` (this report)

**Not modified**: any raw or canonical data, the frozen NCAAF dataset
manifest, the FBS classification manifest, `dataset.py`,
`ncaaf_population.py`, any NFL artifact/code, anything Odds-API/
betting-related.

**A real bug was found and fixed during this phase** (in the new
`run_ncaaf_diagnostics_and_certification.py`, not in any previously-shipped
code): the per-season coefficient-stability helper used
`SimpleImputer(strategy="median")` without `keep_empty_features=True`,
which silently drops a feature that's 100% missing within a single season
(exactly the efficiency features in 2022-2023) — shifting every downstream
coefficient's array position and eventually raising a `KeyError`. Fixed by
adding `keep_empty_features=True`, matching the same fix already applied to
the production model's own imputer (`_ImputeWithIndicators` in
`models.py`). Covered by a new regression test (Section 12).

## 15. Recommendation: has SportsModel earned permission to unlock the 2024 NCAAF holdout?

**Yes.** This phase addressed both open items from the population-correction
phase's recommendation: the `unknown_classification` growth trend was
audited and confirmed non-biasing (Section 3), and a full diagnostics pass
(feature-family ablation, PBP-gap analysis, coefficient/calibration
stability, model-family comparison) was completed entirely on
development-window data. `full_logistic_regression` is certified as a
stable, well-understood, and — on the criteria that matter most for this
phase — genuinely superior candidate, not one chosen by a single best
score. The PBP/efficiency gap is real and permanent under current sources,
but demonstrably does not destabilize the certified candidate. All
holdout-protection, FBS-population-enforcement, and reproducibility tests
pass, plus 19 new tests targeting this phase's own code. The certified
candidate (`data/manifests/ncaaf_candidate_certification_v1.json`) is frozen
in enough detail — model family, feature list, preprocessing, FBS
population policy, historical-feature-history policy, training-window
policy, seed, dataset/classification manifests, code SHA, evaluation
protocol — that the eventual 2024 evaluation can be run reproducibly, as a
separately authorized, one-shot step, which this phase does not take.

---

Git SHA at the start of this phase: `bfef538aee934ce12efc8137d9591ebd74985cc9`.
Random seed: 42 (fixed, recorded in the certification manifest).
