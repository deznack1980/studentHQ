# NCAAF FBS modeling-scope correction — report

Phase: NCAAF Population Correction — FBS Modeling Scope. Establishes an
explicit, auditable, season-aware FBS-vs-FBS canonical modeling population
for NCAAF, in place of the full mixed-division population used in the
initial walk-forward pass (`docs/football_ncaaf_walk_forward_report.md`).
**No raw or canonical data was deleted, modified, or regenerated.** No Odds
API reference exists anywhere in the new code (verified by grep and by a
new static test). Season 2024 was never loaded, queried, or evaluated for
training/selection purposes (verified by the same tokenize-based static
guard used throughout this project, plus the existing `HoldoutProtectionError`
gate, which every new script still goes through unmodified). No candidate is
certified in this phase, and no final-holdout evaluation was started.

## 1. Root cause of the ~300 → ~700 team increase

**Confirmed, with direct evidence — not the population that changed, the
division mix did.** Extracting CFBD's own `home_division`/`away_division`
fields (present in the already-ingested raw schedule files, never
previously normalized into `games`) and counting distinct teams per
division per season:

| Season | FBS | FCS | Div II | Div III | Unknown |
|---|---|---|---|---|---|
| 2016 | 128 | 125 | 36 | 1 | 12 |
| 2017 | 130 | 124 | 28 | 4 | 10 |
| 2018 | 130 | 125 | 33 | 5 | 12 |
| 2019 | 130 | 126 | 34 | 4 | 16 |
| 2020 | 127 | 17 | 5 | 0 | 0 |
| 2021 | 130 | 128 | 165 | 5 | 22 |
| 2022 | 131 | 130 | **164** | **241** | 31 |
| 2023 | 133 | 128 | 164 | 240 | 39 |
| 2024 | 134 | 129 | 164 | 241 | 41 |
| 2025 | 136 | 129 | 163 | 240 | 31 |

**FBS is essentially flat at 127-136 teams for all 10 seasons. FCS is flat
at 124-130 except a well-known real-world COVID dip in 2020 (many FCS
programs postponed their season to spring 2021).** The entire ~300→~700
jump is Division II and Division III coverage: both are barely present
2016-2020 (0-36 teams combined) and then jump sharply starting 2021 (165 D-II
teams) and especially 2022 (241 D-III teams, on top of 164 D-II). **Upstream
source/coverage reason**: cfbfastR-data's per-season schedule files
themselves broadened their division coverage starting around 2021-2022 —
this is a real characteristic of the upstream source (confirmed by direct
inspection of the raw files already in this repo; no external fetch was
needed), not a SportsModel ingestion defect. No duplicate-row bug was found
(checked: `game_id` unique, no duplicate `(home,away,commence_time)`
triples in any season).

**This means SportsModel's decision to scope the NCAAF product to FBS is
not just a product choice — it also happens to resolve the population-
non-stationarity concern** flagged in the prior phase's report: FBS-vs-FBS
game counts are stable at ~720-760 per season across the entire 2016-2025
window (Section 5), unlike the raw mixed population.

## 2. Authoritative classification source

CFBD's own `home_division`/`away_division` fields in the raw cfbfastR
schedule CSVs already registered in `raw_source_files` (the exact same files
`normalize_games` used to build `games` — confirmed by cross-referencing the
registry, not re-fetched or assumed). Values: `fbs`, `fcs`, `ii`, `iii`, or
`NA` (mapped to `unknown`). This is genuinely season-scoped at the source —
each season's schedule file records that team's division *for that season*,
so no "current membership applied retroactively" risk exists by
construction. **No team name matching, no manual mapping, no fabrication.**

Built by `build_ncaaf_team_classification.py` into
`data/manifests/ncaaf_team_division_by_season.json` — read-only against the
raw CSVs and against `raw_source_files` (to discover which files are
canonical); writes only this new artifact. **Zero conflicting classification
records found** (every team has a single, internally-consistent division
value within each season it appears in).

**Real division transitions confirmed** (proof that season-aware
classification, not "current membership," is essential) — 21 teams changed
division across the 2016-2025 window. Example used directly in this phase's
tests: `NCAAF-324` is classified `fcs` in 2016 and `fbs` every season
2017-2025 — a real FCS→FBS promotion (a well-known, common NCAAF phenomenon;
e.g. Liberty, Coastal Carolina, James Madison, and Sam Houston all made this
exact transition during this decade).

## 3. FBS teams by season

See the "FBS" column in Section 1's table: 127-136 FBS teams every season,
2016-2025.

## 4. Total games by season before filtering

(From `data/experiments/ncaaf_fbs_exclusion_report.json`, `total` per
season — the same regular-season, decisive-outcome game counts the original
mixed-population walk-forward used.)

| Season | Total games (mixed population) |
|---|---|
| 2016 | 1,502 |
| 2017 | 1,505 |
| 2018 | 1,511 |
| 2019 | 1,577 |
| 2020 | 563 |
| 2021 | 2,408 |
| 2022 | 3,651 |
| 2023 | 3,581 |
| 2025 | 3,739 |
| **Total** | **20,037** |

## 5. FBS-vs-FBS games by season, and excluded counts by reason

| Season | Total | **Eligible (FBS-vs-FBS)** | FBS-vs-FCS | FCS-vs-FCS | Non-FBS (other combos) | Unknown |
|---|---|---|---|---|---|---|
| 2016 | 1,502 | **719** | 113 | 616 | 42 | 12 |
| 2017 | 1,505 | **736** | 98 | 625 | 35 | 11 |
| 2018 | 1,511 | **733** | 112 | 607 | 44 | 15 |
| 2019 | 1,577 | **734** | 114 | 662 | 44 | 23 |
| 2020 | 563 | **508** | 34 | 15 | 6 | 0 |
| 2021 | 2,408 | **732** | 117 | 629 | 889 | 41 |
| 2022 | 3,651 | **734** | 120 | 640 | 2,097 | 60 |
| 2023 | 3,581 | **750** | 118 | 609 | 2,022 | 82 |
| 2025 | 3,739 | **762** | 126 | 687 | 2,102 | 62 |
| **Total** | **20,037** | **6,408** | 952 | 5,090 | 7,281 | 306 |

No `EXCLUDED_OTHER` ("fbs vs Div-II/III", not one of the two specifically-
named buckets) occurred at all in the real data — consistent with real-world
NCAAF scheduling, where FBS teams essentially never schedule Division II/III
opponents.

**The eligible FBS-vs-FBS population is remarkably stable across the whole
window — roughly 720-760 games every season, 2016 through 2025 (2020's dip
to 508 is the same real COVID effect noted in Section 1).** This directly
resolves the population-composition concern flagged in the prior phase.

Development matrix (2016-2023 only, the training/validation universe):
**16,298 → 5,646 games** after the FBS-vs-FBS filter.

## 6. Handling of FBS-vs-FCS games in historical feature calculations — tested, not assumed

Two policies were empirically compared (`analyze_ncaaf_historical_feature_policy.py`,
using `rolling_win_rate_5`/`rolling_point_diff_5` computed both ways):

- **Policy A**: a team's rolling stats use only its prior *FBS-vs-FBS*
  games this season.
- **Policy B**: a team's rolling stats use *all* its prior games this
  season, including any against FCS/lower-division opponents (this is what
  the existing, already-generated `feature_store` values reflect — no
  FBS-scoping existed when they were computed).

Both policies are point-in-time safe (a game played before kickoff is
legitimate pregame information regardless of the opponent's division) — the
question is whether mixing in FCS-opponent games measurably helps or
distorts the FBS-vs-FBS predictive signal.

**Exposure**: 86.7% of team-game rows have at least one non-FBS opponent
somewhere in that season's prior-game history — this is not a rare edge
case, the two policies genuinely differ for the large majority of
observations.

**Walk-forward log loss, same chronological methodology, FBS-vs-FBS target
games only:**

| Eval season | Policy A (FBS-only history) | Policy B (all-history, current production) |
|---|---|---|
| 2019 | 0.6118 | **0.6116** |
| 2020 | 0.6380 | **0.6364** |
| 2021 | 0.6227 | **0.6152** |
| 2022 | **0.6312** | 0.6321 |
| 2023 (validation) | 0.6124 | **0.6103** |
| **Mean** | 0.6232 | **0.6211** |

**Policy B (current production behavior) wins on 4 of 5 origins and on the
mean.** The most likely explanation: requiring "≥5 qualifying prior games"
(the same threshold the production features already use) means Policy A
throws away real, informative games without meaningfully improving
signal-to-noise — a team's performance against an FCS opponent still
carries real information about form and execution, and excluding those
games mostly just shrinks the effective sample per rolling window (more
missingness, noisier means) rather than removing distortion.

**Recommendation: keep Policy B (the existing production behavior).** This
was tested, not assumed, per the phase's explicit instruction, and it means
**no feature regeneration is needed** — the already-computed `feature_store`
rolling/team-form values for NCAAF remain the statistically defensible
choice for the FBS-scoped model too. The FBS-vs-FBS restriction should be
applied only at the *target-game* (training/evaluation-row) level, not to
how each individual feature's own history is computed.

## 7. Revised development matrix size

| | Games |
|---|---|
| Original NCAAF development matrix (2016-2023, mixed population) | 16,298 |
| **FBS-vs-FBS-only development matrix (2016-2023)** | **5,646** |
| Full loadable window incl. reserved 2025 (mixed) | 20,037 |
| Full loadable window incl. reserved 2025 (FBS-only) | 6,408 |

Feature count unchanged: 26 (no personnel features for NCAAF, per the prior
phase). Dataset manifest unchanged (`7ef56abe-b839-47f1-82a1-6fbbea1575cd`)
— the FBS filter is applied after loading, not by altering the frozen
dataset contract.

## 8. Walk-forward metrics by model and season (FBS-vs-FBS only)

| Model | 2019 | 2020 | 2021 | 2022 | 2023 (validation) |
|---|---|---|---|---|---|
| naive_base_rate | 0.6737 | 0.6865 | 0.6811 | 0.6793 | 0.6799 |
| simple_heuristic_lr | 0.6100 | 0.6386 | 0.6137 | 0.6318 | 0.6039 |
| **full_logistic_regression** | **0.5888** | 0.6198 | 0.6085 | 0.6271 | **0.5922** |
| hist_gradient_boosting | 0.6026 | **0.6107** | 0.6191 | **0.6273*** | 0.5963 |
| calibrated_hist_gradient_boosting | 0.5897 | 0.6189 | **0.6061** | 0.6385 | 0.6049 |

(*0.6271 vs 0.6273 — full_logistic_regression and hist_gradient_boosting are
effectively tied in 2022, a 0.0002 gap.)

(LL = log loss, lower is better; n=508-762 per origin, see
`data/experiments/ncaaf_fbs_walk_forward_log.jsonl`, 25 records, each tagged
`population_scope: "fbs_vs_fbs_only"` and the classification manifest ID
used.) Every model beats `naive_base_rate` on log loss in every origin.

## 9. Comparison with the previous mixed-population results

| | Mixed population (prior phase) | **FBS-vs-FBS only (this phase)** |
|---|---|---|
| Development games | 16,298 | 5,646 |
| Best 2023-validation model | `hist_gradient_boosting` (0.5646) | `full_logistic_regression` (0.5922) |
| Origin-win pattern | HGB/calibrated-HGB win 3 of 5 origins | `full_logistic_regression` wins or ties-best in 3 of 5 origins (2019, 2022-tied, 2023) |
| Population stability | Team count 300→700+ across the window (non-stationary) | ~720-760 eligible games/season throughout (stable) |

**This is a materially more trustworthy comparison than the prior phase's.**
With the much larger mixed population (~20K games, ~700 teams by the end),
`hist_gradient_boosting` had enough raw volume to outperform logistic
regression — but that volume came disproportionately from Division II/III
games added late in the window, games structurally irrelevant to an
FBS-focused product and a likely source of the earlier non-stationarity
concern. Once scoped to the actual product population (FBS-vs-FBS, a much
smaller ~5,646-game development set), the pattern **reverts to what NFL
already showed**: `full_logistic_regression` is the most consistently
strong candidate, and the nonlinear gradient-boosting models no longer have
enough same-population data to reliably outperform it. This is a coherent,
not contradictory, evolution of the earlier finding — it doesn't overturn
the mixed-population numbers (kept, undeleted, in
`ncaaf_walk_forward_log.jsonl` for the record), it clarifies which of the
two more directly represents the FBS-focused product's data regime.

## 10. Data-quality concerns carried forward / newly found

- **Efficiency features remain 100% missing for 2022-2025** (cfbfastR has
  no play-by-play past 2021) — unchanged from the prior phase, still real,
  still disclosed, and now applies identically within the FBS-only universe
  (efficiency features contribute no signal for the 2022/2023 FBS-only
  origins either).
- **`unknown_classification` exclusions grow over time** (12 in 2016 to
  60-82 in 2022-2025) — likely the same upstream-coverage-expansion effect
  from Section 1 introducing more schedule rows with missing division data
  as more marginal/lower-visibility programs get included. Not a defect in
  this phase's classification logic (it correctly refuses to guess), but
  worth monitoring if `unknown_classification` continues growing in future
  seasons.
- **This phase does not regenerate NCAAF features.** Section 6's tested
  recommendation (keep Policy B) means this is not a blocker, but if a
  future phase ever changes that recommendation, `feature_store` would need
  actual regeneration — a bigger, separately-scoped effort.

## 11. Tests

`tests/test_ncaaf_fbs_population.py` — 23 tests, all passing:

- **Classification data model** (6): correct season-scoped lookup; unknown
  team; unknown season; `"conflict"` treated as unknown, never guessed;
  load-error on missing manifest; round-trip of a written manifest.
- **Eligibility policy partition** (7): FBS-vs-FBS eligible; FBS-vs-FCS
  excluded (both orders); FCS-vs-FCS excluded; non-FBS (neither side FBS,
  not FCS-vs-FCS) excluded; FBS-vs-(II/III) excluded under the `other`
  reason; unknown-either-side excluded even when the other side is FBS;
  full exhaustiveness check across every division-pair combination.
- **Point-in-time safety** (2): a fixture division transition produces
  different eligibility verdicts in different seasons (proves no
  season-to-season fallback); a **real-data** confirmation using the actual
  `NCAAF-324` FCS→FBS transition found in this phase.
- **`filter_to_fbs_universe`** (1, fixture db): only the true FBS-vs-FBS
  fixture game survives; exclusion-by-reason counts are exactly correct.
- **No holdout/Odds-API interference** (6): `ncaaf_population.py` never
  uses `allow_holdout=True`, has no Odds reference; the classification
  builder has no Odds reference; the two Task 6/7 scripts have no
  executable-code `2024` token (tokenize-based) and no Odds/ROI/bet-
  generation identifier.
- **NFL unaffected** (1): `load_development_matrix(league="NFL")` still
  returns the exact same 2,357-game matrix and manifest ID.
- **Real-data confirmation tests** skip gracefully (not fail) if the
  classification manifest hasn't been built in a given checkout, rather
  than asserting on data that may not exist in every environment.

No existing test's assertions were weakened.

## 12. Files created/modified

**Created:**
- `build_ncaaf_team_classification.py`
- `SportsModel/model_training/ncaaf_population.py`
- `analyze_ncaaf_historical_feature_policy.py`
- `train_ncaaf_fbs_walk_forward.py`
- `tests/test_ncaaf_fbs_population.py`
- `data/manifests/ncaaf_team_division_by_season.json` (the classification reference)
- `data/experiments/ncaaf_fbs_exclusion_report.json`
- `data/experiments/ncaaf_fbs_walk_forward_log.jsonl` (25 records)
- `data/experiments/ncaaf_historical_feature_policy_report.json`
- `docs/football_ncaaf_fbs_population_correction.md` (this report)

**Not modified**: any raw file, any canonical schema/table, any dataset
manifest, `dataset.py`'s FeatureMatrix construction, the original
`ncaaf_walk_forward_log.jsonl` (kept as the historical mixed-population
record), any NFL code/data/artifact, anything Odds-API/betting-related.

## 13. Final test results

Full suite: **224 passed** (201 before this phase + 23 new in
`tests/test_ncaaf_fbs_population.py`). No existing test was modified or
weakened.

## 14. Recommendation before candidate certification

**Do not certify yet — but this phase substantially de-risks the path to
certification.** Recommended before certifying an NCAAF candidate:

1. Treat the FBS-vs-FBS-only development matrix (5,646 games, 2016-2023) as
   the canonical NCAAF modeling population going forward; the mixed-
   population results are retained for the record but should not be used
   for future model selection.
2. `full_logistic_regression` is now the strongest, most consistent
   candidate under the corrected population (mirroring NFL) — a reasonable
   default to carry into a formal NCAAF diagnostics-and-certification phase
   (mirroring `docs/football_nfl_diagnostics_and_certification.md`):
   feature-family ablation, coefficient/calibration stability, and a
   certification decision.
3. The `unknown_classification` growth trend (Section 10) is worth a quick
   check in that future phase — confirm it isn't concentrated in a way that
   would bias which FBS teams get excluded.
4. Efficiency-feature unavailability for 2022-2025 (Section 10) should be
   weighed in that same phase's feature-ablation step, exactly as planned
   for NFL.

## 15. Hard rules honored

No raw data deleted. No classification fabricated (sourced only from CFBD's
own division field, already in ingested files). No access to the 2024
holdout (schedule/classification metadata for 2024 was processed as part of
the classification reference — the same treatment 2024's *schedule* already
receives elsewhere in this project — but 2024 *outcomes* were never loaded,
queried, or evaluated anywhere in this phase; `load_development_matrix`'s
existing `HoldoutProtectionError` gate is untouched and still enforced). No
Odds API call. No bet generated. No candidate certified. No final-holdout
evaluation started.

---

Random seed: 42 (fixed, recorded per experiment in the JSONL logs).
