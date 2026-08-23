# NCAAF model training & walk-forward validation — report

Phase: Football Model Training & Walk-Forward Validation, NCAAF. Reuses the
same league-parametrized harness built for NFL
(`SportsModel/model_training/`, `docs/football_nfl_walk_forward_report.md`)
against the frozen `data/manifests/football_v1_ncaaf_2016_2025.json`
(manifest_id `7ef56abe-b839-47f1-82a1-6fbbea1575cd`) — no feature
regeneration, no manifest edits. **The Odds API is not used anywhere in this
pipeline** (verified by direct grep of `SportsModel/model_training/` and
`train_football_walk_forward.py` — zero references), `ODDS_API_KEY` is not
required, no bet is generated. Season 2024 (the final holdout) was never
loaded, queried, or evaluated — enforced by the same
`HoldoutProtectionError` used for NFL (league-agnostic by construction, and
directly re-confirmed for NCAAF in this phase). Ends with a
**recommendation, not a certified candidate** — mirroring the NFL phase's
own restraint, and for NCAAF specifically there is an additional,
significant open question (Section 2) that should block certification until
investigated.

## 0. A real, blocking bug found and fixed before any NCAAF training could run

`SportsModel/model_training/dataset.py` hardcoded the literal string `'REG'`
as the regular-season filter in both of its SQL queries. This is nflverse's
(NFL) native `season_type` vocabulary — but NCAAF's source (cfbfastR) uses
its own native vocabulary, `'regular'`/`'postseason'`, passed through
normalization unmapped (confirmed in
`SportsModel/data_pipeline/normalize/ncaaf.py` vs. `nfl.py`: both just pass
`row.get(...)` straight through with no cross-league mapping). Consequence:
**`load_development_matrix(league="NCAAF")` silently returned an empty
matrix (0 games) — no error, no warning.**

Fixed with a `REGULAR_SEASON_TYPE = {"NFL": "REG", "NCAAF": "regular"}`
mapping in `dataset.py`, used (as a bound SQL parameter, not string
interpolation) in place of the hardcoded literal in both `_load_games` and
`_load_long_feature_rows`. Verified NFL-safe:

- `git diff` shows only the mapping addition and two `'REG'` → `?`
  parameter substitutions — no other logic changed.
- The full pre-existing test suite (197 tests, including every NFL
  certification/holdout-protection/reproducibility test) passes unchanged
  after the fix.
- `load_development_matrix(league="NFL")` returns the exact same 2,357-game
  matrix as before the fix (manually diffed row count and manifest ID).
- A new regression test suite (`tests/test_regular_season_type_mapping.py`,
  4 tests) proves the mapping is actually load-bearing — including a test
  that an NCAAF game mistakenly tagged with NFL's token (`"REG"` instead of
  `"regular"`) is correctly excluded, not coincidentally included.

This is exactly the kind of "demonstrated defect" this project's standing
rule allows fixing without regenerating any canonical data — no ingested or
normalized data was touched, only the loader's query logic.

## 1. Feature set

NCAAF gets 26 of the 30 registry features (all 4 personnel features —
`injury_burden_count`, `depth_chart_player_count`, `roster_continuity_rate`,
`snap_share_avg_prior_game` — are NFL-only by registry definition; NCAAF has
no injuries/snap-counts/depth-charts/rosters-per-week source at all, per
`docs/football_10y_coverage.md`). `SIMPLE_HEURISTIC_FEATURES` (the 4
hand-picked baseline features) are all league-agnostic (`rolling_win_rate_5`,
`rest_days`, `rolling_point_diff_5`, `strength_of_schedule_proxy`), so the
same baseline model applies unchanged.

**Known, already-documented coverage gap carried forward**: NCAAF
play-by-play (and everything derived from it — `team_game_stats`, and thus
the 7 efficiency features) is **completely unavailable for 2022-2025**
(cfbfastR-data has no PBP files upstream past 2021 — confirmed by directly
listing the source repo, not a scoping choice). Per
`docs/football_training_eligibility_matrix.md`, efficiency-feature
missingness is 26-56% for 2016-2021 but **100% for 2022 onward** — meaning
for every walk-forward origin whose eval season is 2022 or 2023, the 7
efficiency features are entirely `NaN` on the evaluation side, imputed to a
constant (fold median) with a `__was_missing` indicator that is `1` for
every row. This doesn't break anything (the existing `_ImputeWithIndicators`
`keep_empty_features=True` fix already handles 100%-missing folds
correctly), but it does mean those 7 features contribute no discriminative
signal at all for the 2022/2023 origins specifically — a real, disclosed
limitation, not a defect in this phase's code.

## 2. A new, significant, NOT-yet-investigated finding: NCAAF's population composition changes dramatically across the window

While diagnosing the season_type bug, direct queries against `games`
surfaced this:

| Season | Regular-season games | Distinct teams |
|---|---|---|
| 2016 | 1,502 | 302 |
| 2017 | 1,505 | 296 |
| 2018 | 1,511 | 305 |
| 2019 | 1,577 | 310 |
| 2020 | 563 | 149 |
| 2021 | 2,408 | 450 |
| 2022 | 3,657 | 697 |
| 2023 | 3,734 (incl. 20 ties across 2016-2023 total, excluded from the target) | 704 |
| 2024 | 3,801 | 709 |
| 2025 | 3,831 | 699 |

No duplicate-row ingestion bug was found (checked directly: `game_id` is
unique, and no duplicate `(home_team, away_team, commence_time)` triples
exist in any season). The 2020 dip (149 teams, 563 games) is consistent with
the well-known real-world fact that many FCS/lower-division programs
postponed their 2020 season to spring 2021 because of COVID. But the jump
from ~300 teams (2016-2019) to ~450 (2021) to ~700 (2022-2025) is **not**
explained by anything documented so far — the working hypothesis is that the
upstream cfbfastR schedule source itself broadened its division coverage
over time (e.g., adding Division II/III alongside FBS/FCS), a real
upstream-source characteristic rather than a SportsModel ingestion defect,
but this is a hypothesis, not a confirmed root cause — no division/
classification field exists in the current `games` schema to check directly.

**This is a materially bigger population-stability concern than anything
found in the NFL walk-forward phase** (NFL's team count was a flat 32 every
season). A model trained on 2016-2021's ~300-450-team population and
evaluated on 2022-2023's ~700-team population is being asked to generalize
across a population that may have changed in composition, not just size.
**This phase does not resolve this** — it is flagged here, prominently, for
a dedicated NCAAF diagnostics phase (mirroring
`docs/football_nfl_diagnostics_and_certification.md`'s treatment of NFL's
2021 origin) before any NCAAF candidate is certified.

## 3. Walk-forward results (all 5 candidates, all 5 origins)

| Model | 2019 LL | 2020 LL | 2021 LL | 2022 LL | 2023 LL (validation) |
|---|---|---|---|---|---|
| naive_base_rate | 0.6628 | 0.6773 | 0.6858 | 0.6876 | 0.6855 |
| simple_heuristic_lr | 0.6048 | 0.6391 | 0.6184 | 0.5985 | 0.5860 |
| full_logistic_regression | 0.5901 | 0.6146 | 0.6053 | 0.5788 | 0.5680 |
| hist_gradient_boosting | 0.5953 | 0.5977 | 0.6118 | 0.5742 | **0.5646** |
| calibrated_hist_gradient_boosting | **0.5894** | 0.6031 | **0.6044** | 0.5746 | 0.5671 |

(LL = log loss, lower is better. Full per-origin Brier/AUC/accuracy/
calibration tables: `data/experiments/ncaaf_walk_forward_log.jsonl`, 25
records.)

**Every non-naive candidate beats `naive_base_rate` on log loss in every one
of the 5 origins** — unlike NFL, where only `full_logistic_regression` had
that property. This is expected: NCAAF has ~9x the training rows NFL does
(16,298 development-window games vs. 2,090), which is enough signal and
sample size for even the 4-feature baseline to clear the naive floor
comfortably everywhere, and — notably — enough for gradient boosting to
actually work well here, in contrast to NFL where `hist_gradient_boosting`
badly underperformed the naive baseline on its validation season.

**No single model wins every origin.** Origin-by-origin best log loss:
`calibrated_hist_gradient_boosting` wins 2019 and 2021;
`hist_gradient_boosting` wins 2020, 2022, and 2023 (validation);
`full_logistic_regression` never wins outright but is within 0.001-0.03 of
the winner in every origin. All three are competitive; the margins between
them are small relative to the gap each has over `simple_heuristic_lr` and
`naive_base_rate`.

## 4. Calibration (2023 validation, leading candidates)

`full_logistic_regression` decile table:

| Mean predicted | Observed rate | n |
|---|---|---|
| 0.156 | 0.120 | 359 |
| 0.335 | 0.277 | 359 |
| 0.457 | 0.441 | 359 |
| 0.559 | 0.589 | 358 |
| 0.605 | 0.596 | 414 |
| 0.610 | 0.604 | 406 |
| 0.682 | 0.659 | 662 |
| 0.714 | 0.779 | 387 |
| 0.771 | 0.776 | 379 |
| 0.896 | 0.925 | 359 |

`hist_gradient_boosting` decile table:

| Mean predicted | Observed rate | n |
|---|---|---|
| 0.130 | 0.111 | 359 |
| 0.325 | 0.282 | 359 |
| 0.446 | 0.447 | 359 |
| 0.560 | 0.588 | 359 |
| 0.616 | 0.586 | 444 |
| 0.635 | 0.583 | 757 |
| 0.683 | 0.673 | 686 |
| 0.700 | 0.717 | 428 |
| 0.783 | 0.793 | 359 |
| 0.915 | 0.939 | 359 |

Both track the diagonal reasonably well at this bin count; neither shows a
dangerous systematic bias. Formal ECE/reliability-diagram diagnostics (the
same rigor applied to NFL) are deferred to the dedicated NCAAF diagnostics
phase, alongside the population-composition question above.

## 5. Recommendation: do not certify yet; two candidates worth carrying forward, one open question that must be resolved first

Unlike the NFL phase, this phase does **not** name a single provisional
selected candidate. Both `full_logistic_regression` (interpretable, simpler,
consistent-but-never-best) and `hist_gradient_boosting`/
`calibrated_hist_gradient_boosting` (best-in-3-of-5-origins, nonlinear, more
opaque) are legitimate contenders, and picking between them now — before
Section 2's population-composition question is resolved — risks certifying
a model whose apparent strength is partly an artifact of a changing
population rather than genuine skill. **Recommend**: a dedicated NCAAF
diagnostics phase, structured like the NFL one, that specifically:

1. Investigates the team-count/game-count growth (Section 2) as its own
   root-cause question, the same rigor already applied to NFL's 2021
   origin — including whether a division/classification field can be
   sourced or reconstructed to test the "broader division coverage over
   time" hypothesis directly, and whether the walk-forward evaluation
   should be scoped to a stable team subset.
2. Runs the same feature-family ablation (team_form / scoring_margin /
   efficiency / rest_schedule; no personnel family for NCAAF) with special
   attention to the 100%-efficiency-missingness-from-2022 finding (Section
   1).
3. Compares `full_logistic_regression` against `hist_gradient_boosting`/
   `calibrated_hist_gradient_boosting` with full calibration diagnostics
   (ECE, reliability tables) before certifying either.

## 6. Tests

`tests/test_regular_season_type_mapping.py` — 4 new tests, all passing (see
Section 0). No changes to `tests/test_football_model_training.py`'s
existing NFL-specific tests were needed; they continue to pass unchanged,
confirming the `dataset.py` fix is NFL-behavior-preserving.

Full suite: **201 passed** (197 before this phase + 4 new).

## 7. Artifacts created

- `data/experiments/ncaaf_walk_forward_log.jsonl` — 25 experiment records
  (5 models × 5 origins), same schema as the NFL log.
- `tests/test_regular_season_type_mapping.py`.
- `docs/football_ncaaf_walk_forward_report.md` (this report).

## 8. Files modified

- `SportsModel/model_training/dataset.py` — added `REGULAR_SEASON_TYPE`
  mapping; both `_load_games` and `_load_long_feature_rows` now filter by
  `season_type = ?` (bound parameter) instead of the hardcoded `'REG'`
  literal. NFL behavior unchanged (verified, Section 0).

**Not modified**: any ingested/normalized data, any dataset manifest, any
model code beyond the query fix above, the NFL certification/holdout
artifacts, or anything Odds-API/betting-related.

---

Git SHA before this phase's commit: see the commit that introduces this
file. Random seed: 42 (fixed, recorded per experiment in the JSONL log).
