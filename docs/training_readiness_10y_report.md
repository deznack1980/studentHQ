# Football 10-Year Training Readiness Gate — final report

Executes `docs/TRAINING_READINESS_10Y.md` (approved gate). Covers NFL and
NCAAF, historical target 2016-2025 inclusive, 2026 treated as forward/
out-of-sample validation only. No model training, tuning, calibration, bet
ranking, or production prediction generation was performed. The Odds API
was never called and `ODDS_API_KEY` was never required.

## 1. Baseline test results

125 tests passed before this phase's changes (`python -m pytest -q`).

## 2. Production ledger status and accidental-MLB-write disposition

- Canonical ledger (`sports_intelligence.db`, `predictions` table) row count
  at the start of this phase: **1,866**. Unchanged at the end of this phase.
- The previously reported accidental write was identified deterministically:
  **923 rows**, `model_name='mlb_team_strength'`, `model_version='1.0.0'`,
  `created_at` between `2026-08-23T05:14:55.628936+00:00` and
  `2026-08-23T05:15:11.097128+00:00` (all rows with `created_at` on
  2026-08-23; the prior 943 rows are all dated 2026-08-22 or earlier).
- **Root cause confirmed:** `mlb_pick_engine.py` had its entire
  pick-generation-and-ledger-write pipeline as unguarded top-level module
  code, so `import mlb_pick_engine` executed it. Fixed by moving that logic
  into `main()` behind `if __name__ == "__main__":`. `daily_run.py` invokes
  this script via `subprocess.run([sys.executable, "mlb_pick_engine.py"],
  ...)`, which always runs as `__main__` regardless of the guard, so
  production behavior is unchanged — only a bare `import` (e.g. a
  verification/regression check) is now inert.
- **Disposition of the 923 rows: left in place, not deleted.** They are real
  model output from the frozen pick engine, not fabricated data. Disclosed
  via 923 new, purely additive rows in `prediction_audit`
  (`action='accidental_write_disclosed'`, one per affected `prediction_id`,
  payload describing the incident, root cause, and remediation). Nothing in
  `predictions` itself was mutated. This matches the gate doc's preference
  order: reversible metadata correction / documented disclosure over
  deletion.
- **Regression test added:** `tests/test_mlb_import_safety.py` (3 tests) —
  compiles cleanly, a bare `import` in a subprocess against an isolated temp
  ledger writes zero rows, and an AST-level check that no pipeline code
  exists outside `main()`/the `__main__` guard.
- **Self-caught second incident, disclosed to the operator:** while verifying
  the fix, running `python mlb_pick_engine.py` directly (to confirm the
  guard doesn't break the real subprocess invocation path) executed the real
  pipeline against the production ledger a second time, writing another 923
  duplicate rows (`created_at` 07:48:45–07:48:55). This was surfaced
  immediately, the operator was asked how to handle it, and — per their
  explicit choice — only that second, deterministically-identified,
  self-inflicted batch was deleted (`DELETE FROM predictions WHERE
  created_at > '2026-08-23T05:15:11.097128+00:00'`, 923 rows), restoring the
  ledger to exactly 1,866. The original incident's 923 rows were never
  touched.

## 3. NFL coverage, 2016-2025

See `docs/football_10y_coverage.md` for the full per-season matrix. Summary:
games/results, play-by-play, rosters, snap counts, injuries, and depth
charts are all `COMPLETE` for every season 2016-2025. Player game stats is
`COMPLETE` for 2016-2024 and `PARTIAL` for 2025 (nflverse's combined
`player_stats.csv` genuinely has no 2025 rows yet — confirmed directly
against the raw file, not a normalization defect). Participation is
raw-ingested for 2016-2025 but `NOT INGESTED` at the normalization layer (no
`participation` table exists yet — same finding as the prior single-season
phase). Rankings is `UNAVAILABLE` (no formal NFL weekly poll exists).

## 4. NCAAF coverage, 2016-2025

Games/results, rosters, and player stats are `COMPLETE` for all ten seasons.
Play-by-play (and team_game_stats, derived from it) is `COMPLETE` for
2016-2021 and `UNAVAILABLE` for 2022-2025 — a real, confirmed upstream gap
(cfbfastR-data has no 2022-2025 PBP files at all). Snap counts, injuries,
depth charts, participation, and rankings are `UNAVAILABLE` for every season
— no source exists in this environment (no `CFBD_API_KEY`), consistent with
the prior phase's research; nothing was fabricated to fill these gaps.

## 5. New datasets ingested, source/licensing status

98 new raw files ingested this phase (62 nflverse assets, 36 cfbfastR-data
assets), zero failures. NFL: play-by-play, rosters, snap counts, injuries,
depth charts, and participation widened from 2025-only to 2016-2025 (CC-BY
4.0; participation is CC-BY-SA 4.0, "FTN Data via nflverse" attribution
required). NCAAF: schedules, rosters, and player stats widened to
2016-2025; play-by-play widened to 2016-2021 (the real upstream ceiling).
Every file has a complete provenance sidecar (source, source URL, sha256,
retrieved_at, license, trust status) and an audit report under
`data/audit/`. `data/sources_nflverse.yaml` / `data/sources_cfbfastr.yaml`
document the exact per-season source URLs.

## 6. Normalized row counts by season

See `docs/football_10y_coverage.md` for the full per-season, per-dataset
breakdown (queried directly from `data/normalized/football.db`, not
estimated).

## 7. Feature row counts by season

See `docs/football_training_eligibility_matrix.md`. Totals:
**NFL: 165,660 feature_store rows** (2,761 target games × 2 teams, 30
features/team-game). **NCAAF: 1,445,340 feature_store rows** (24,089 target
games × 2 teams, 26 applicable features/team-game — NCAAF has no personnel
features).

## 8. Missingness/coverage analysis

Per-season, per-family missingness is in
`docs/football_training_eligibility_matrix.md`; per-feature missingness is
in each league's frozen manifest (`data/manifests/football_v1_*_2016_2025.json`,
`missingness_summary`). Pattern: core team-form missingness (~26-51%) comes
from rolling-window features needing history (`insufficient_prior_games`,
expected and highest early in a season). NFL personnel missingness dropped
to 0% for 2017-2025 once depth-chart/injury/snap-count coverage was
widened to match schedule coverage (was ~92-96% in the prior single-season
pass). NCAAF efficiency missingness is 100% for 2022-2025 (no PBP source)
and 26-56% for 2016-2021 (PBP-covered seasons). NCAAF personnel missingness
is 100% for every season — no source exists, not a computation gap.

## 9. Training-eligibility matrix

`docs/football_training_eligibility_matrix.md`. All 20 league-seasons
(NFL 2016-2025, NCAAF 2016-2025) are `TRAINING_ELIGIBLE` on the core
team-form family (schedules are complete for the whole window and every
season has feature rows with zero leakage rejections). Efficiency/
personnel/opponent-schedule family coverage is reported per season
separately — a caller of the frozen dataset must check family-level
coverage for the specific features they intend to use, since e.g. NCAAF
2022-2025 is core-eligible but has zero efficiency-family coverage.

## 10. Proposed chronological/walk-forward split

`docs/football_chronological_split_design.md` — design only, not executed.
Proposes 2016-2022 development, 2023 validation, 2024 final untouched test,
2025 held in reserve, 2026 forward/live-paper validation, with a
walk-forward/rolling-origin evaluation loop and no random shuffling across
time for any performance claim.

## 11. Frozen dataset manifest/version(s)

`data/manifests/football_v1_nfl_2016_2025.json` and
`football_v1_ncaaf_2016_2025.json`, generated by
`freeze_dataset_manifest.py` (`SportsModel/training_manifest.py`). Each
contains: dataset version, league, included seasons (2016-2025) and
excluded seasons present in source (pre-2016/2026, where applicable),
feature-set version (`football-v1`), canonical schema version (5),
source/provenance hashes (52 NFL raw files, 30 NCAAF raw files, each with
sha256), row count, full feature list, per-feature missingness summary,
quarantine count, point-in-time policy version (`football-pit-v1`), git
commit SHA, and generation timestamp. Idempotency verified by test
(`tests/test_dataset_manifest.py`).

## 12. Runtime/performance findings

- Raw ingestion: ~7s/file average (98 files, ~12 minutes total for both
  leagues combined).
- Normalization: NFL ~2m30s per full run, NCAAF ~2m15s per full run
  (idempotent — re-running produces identical quarantine counts, verified).
- Feature generation (the actual bottleneck): **NFL 11m34s** for 2,761
  target games (~250ms/game — the slower per-game rate is personnel-feature
  lookups: injuries/depth_charts/snap_counts/rosters, none of which NCAAF
  has). **NCAAF 25m28s** for 24,089 target games (~63ms/game — faster
  per-game but ~8.7x more games than NFL). Total feature-generation wall
  time for the full 2016-2025 backfill: ~37 minutes.
- Architecture bug found and fixed during this phase: `normalize_football_data.py`
  only processed the *latest* raw file per dataset type (via a `_latest()`
  glob), which would have silently discarded 9 of the 10 backfilled seasons
  for every season-scoped NFL dataset type and NCAAF rosters/player-stats.
  Changed to process every raw file (`_all()`), matching the pattern already
  used for NCAAF schedules.

## 13. Leakage and point-in-time validation results

**0 `LeakageRejectedError`s across both leagues' full 2016-2025 regeneration**
(195,589 + 2,262,873 = 2,458,462 feature_store rows written, 0 rejected).
Feature generation was explicitly bounded to target seasons 2016-2025 via a
new `TARGET_SEASON_MIN`/`TARGET_SEASON_MAX` filter in
`generate_football_features.py` (previously unbounded — would have included
2026 and pre-2016 seasons as target/training rows, a real gap closed this
phase). Regression tests: `tests/test_football_10y_window.py` (5 tests)
confirm pre-2016 and 2026 games are excluded as targets but remain queryable
as history, and that the window constants match the gate doc.

## 14. Full test results

**137 passed** (`python -m pytest -q`), up from the 125-test baseline. New
tests added this phase: `test_mlb_import_safety.py` (3), 
`test_football_10y_window.py` (5), `test_dataset_manifest.py` (4), plus one
existing normalize idempotency test strengthened
(`test_rerunning_does_not_duplicate_quarantine_rows`, previously only
asserted the *set* of quarantine reasons stayed constant across reruns —
now asserts exact counts stay constant, after fixing a real bug where
repeated normalize runs were duplicating quarantine rows). Two existing
tests (`test_nflverse_ingest.py`, `test_cfbfastr_ingest.py`) were updated to
reflect the intentionally widened source configs (they asserted a
single-season count that is now, correctly, ten seasons).

## 15. MLB/WNBA regression status

Both leagues remain configured and active
(`SportsModel.leagues.list_leagues()`: MLB and WNBA both `active=True`,
alongside NBA/NFL/NCAAF/NCAAMB/NHL). `tests/test_build_mlb_features.py`,
`tests/test_config.py`, `tests/test_hq_sync.py`, and the new
`tests/test_mlb_import_safety.py` all pass. No MLB/WNBA pipeline code was
modified except the `mlb_pick_engine.py` import-safety fix (Section 2),
which is additive-only (a `def main():` wrapper and a guard) and does not
change any computation, output format, or the production invocation path.

## 16. Files created/modified

**Modified:**
`mlb_pick_engine.py` (import-safety fix),
`normalize_football_data.py` (process all raw files per type, not just latest),
`generate_football_features.py` (2016-2025 target-season bound),
`SportsModel/data_pipeline/normalize/nfl.py` (legacy depth_charts schema support),
`SportsModel/data_pipeline/normalize/quarantine.py` (idempotent quarantine inserts),
`SportsModel/data_pipeline/normalize/schema.py` (quarantine dedup index migration),
`SportsModel/training_manifest.py` (real manifest generation, was scaffolding-only),
`data/sources_nflverse.yaml`, `data/sources_cfbfastr.yaml` (2016-2025 backfill config),
`tests/test_normalize.py`, `tests/test_nflverse_ingest.py`, `tests/test_cfbfastr_ingest.py`.

**Created:**
`generate_football_10y_coverage.py`, `generate_training_eligibility_matrix.py`,
`freeze_dataset_manifest.py`,
`docs/football_10y_coverage.md`, `docs/football_training_eligibility_matrix.md`,
`docs/football_chronological_split_design.md`, `docs/training_readiness_10y_report.md` (this file),
`tests/test_mlb_import_safety.py`, `tests/test_football_10y_window.py`, `tests/test_dataset_manifest.py`,
`data/manifests/football_v1_nfl_2016_2025.json`, `data/manifests/football_v1_ncaaf_2016_2025.json`,
98 new raw data files + provenance sidecars under `data/raw/{nfl,ncaaf}/**` (gitignored, regenerable),
182 audit reports under `data/audit/{nfl,ncaaf}/**` (tracked).

**Database (not committed, gitignored):** `sports_intelligence.db` gained
923 `prediction_audit` rows (Section 2); `predictions` unchanged.
`data/normalized/football.db` rebuilt from a clean state with the widened
2016-2025 raw store.

## 17. Remaining blockers

- **NCAAF play-by-play 2022-2025**: no source exists without a
  `CFBD_API_KEY` (CollegeFootballData.com API). Blocks efficiency-family
  features for those four NCAAF seasons.
- **NCAAF injuries/snap counts/depth charts/participation/rankings**: no
  source found in this environment (same constraint). Blocks the entire
  personnel family and rankings for NCAAF, all ten seasons.
- **NFL rankings**: genuinely unavailable (no formal weekly poll).
- **NFL 2025 player game stats**: nflverse's combined `player_stats.csv`
  does not yet include 2025 rows upstream — expected to resolve itself as
  nflverse publishes the season's stats; not fixable from this side.
- **Participation normalization**: NFL participation is raw-ingested for
  all ten seasons but has no normalization path (`participation` table
  doesn't exist in the canonical schema) — a real, scoped follow-up, not
  attempted this phase.
- **Legacy ledger conflict** (`docs/ledger_consolidation_plan.md`) and the
  missing `sportsdata_mlb_historical_games` table
  (`docs/mlb_pipeline_investigation.md`) are pre-existing, out-of-scope
  MLB issues, unaffected by this phase, still open.
- A pre-existing orphaned raw file, `data/raw/nfl/schedules_results/*__spreadspoke_scores.csv`
  (from an earlier, unrelated Hugging Face ingestion), has no provenance
  sidecar and isn't used by the current normalize pipeline. Not created or
  touched this phase; flagged for cleanup.

## 18. Exact recommendation for the first model-training/backtesting phase

1. Start from the frozen manifests (`data/manifests/football_v1_{nfl,ncaaf}_2016_2025.json`)
   as the fixed input contract — do not silently regenerate features
   mid-phase without minting a new manifest version.
2. Follow `docs/football_chronological_split_design.md`'s walk-forward
   design: fit at each origin 2018→2022, evaluate on the immediately
   following season, select one configuration using 2023 as the validation
   season, and touch 2024 exactly once as the final test.
3. For NFL, the model can reasonably use efficiency and personnel features
   for the full 2016-2025 window (all seasons now have real, non-zero
   coverage per the eligibility matrix) — this is a materially stronger
   starting point than the prior single-season pass.
4. For NCAAF, restrict any efficiency-family feature to 2016-2021 only, or
   explicitly model/impute the 2022-2025 gap as `source_unavailable` rather
   than dropping those seasons entirely — core team-form features remain
   usable for all ten seasons. Do not use personnel features for NCAAF at
   all (100% missing, not a modeling choice).
5. Before training, provision a `CFBD_API_KEY` if closing the NCAAF PBP/
   personnel/rankings gaps is a priority for the next phase — every gap in
   Section 17 was left explicit rather than worked around specifically
   because that key was unavailable here.
6. Keep MLB paper-only and football pre-training exactly as they are today
   until each independently clears its own gate — this phase does not
   change MLB's walk-forward-validation-failed status.

---

Committed and pushed to `sportsmodel-pro/sprint-2-architecture`. Final
commit SHA: `f3e24747428fa42b4c615b156ffc7e397079c5e8`.
