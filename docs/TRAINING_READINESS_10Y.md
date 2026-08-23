# SportsModel Football — 10-Year Training Readiness Gate

Status: APPROVED FOR IMPLEMENTATION

## Strategic scope

NFL and NCAAF remain the immediate priority. MLB and WNBA remain supported first-class SportsModel leagues and must not be removed or broken.

Use a bounded historical target of **2016–2025 inclusive** for football data engineering. Do not spend this phase expanding football history earlier than 2016 unless required to calculate a documented lookback for a 2016 target game; any such warmup data must not become a target/training season.

Treat **2026 as forward/out-of-sample validation** and do not train on 2026 outcomes.

## Hard stop

DO NOT begin predictive model training, hyperparameter tuning, calibration, live odds ingestion, bet ranking, or publication in this phase.

DO NOT call The Odds API or require `ODDS_API_KEY`.

## Priority 1 — Protect production state

1. Record the current canonical prediction-ledger row count before changes.
2. Investigate the previously reported accidental MLB verification write of 923 records.
3. Identify those records deterministically using repository/database evidence.
4. Do not delete them blindly.
5. Prefer a reversible status/metadata correction or documented quarantine if the schema supports it.
6. If safe deterministic remediation cannot be proven, leave records unchanged and document the exact operator action required.
7. Add a regression test preventing import/verification checks from executing MLB prediction generation as a side effect.

## Priority 2 — Ten-year coverage audit

Create `docs/football_10y_coverage.md` covering 2016–2025 separately for NFL and NCAAF.

For each season report source availability and normalized row counts for:

- games/results
- play-by-play
- team game stats
- player game stats
- rosters
- snap counts
- injuries
- depth charts
- participation
- rankings

Classify each season/dataset as COMPLETE, PARTIAL, UNAVAILABLE, or NOT INGESTED.

Do not imply coverage where source data is absent.

## Priority 3 — Close high-value historical gaps

The previous feature phase showed that rich play-by-play/efficiency coverage is materially narrower than game-history coverage.

Acquire and ingest approved source data for **2016–2025** where reliably available, prioritizing:

### NFL
- nflverse schedules/results
- nflverse play-by-play
- rosters
- player stats
- snap counts
- injuries
- depth charts/participation where available with trustworthy timing

### NCAAF
- cfbfastR / sportsdataverse-cfb schedules/results
- play-by-play
- team statistics
- player statistics/rosters where available
- rankings only when point-in-time publication timing is defensible
- CollegeFootballData only where credentials are already available; do not block the entire phase on a missing CFBD key

Do not fabricate unavailable historical injury, depth-chart, snap-count, participation, ranking, roster, or player-stat data.

## Priority 4 — Provenance and licensing

All newly acquired raw files must retain:

- immutable raw copy
- SHA256
- source URL
- retrieval timestamp
- observed/event timestamp where available
- season
- league
- licensing/attribution metadata
- trust status
- schema audit
- leakage audit

No dataset may enter normalized/training-ready status without provenance.

## Priority 5 — Normalize and rebuild features

After coverage acquisition:

1. Re-run canonical normalization only as needed.
2. Preserve lineage.
3. Rebuild Football Feature Set v1 for 2016–2025.
4. Do not include target seasons before 2016.
5. Do not include 2026 outcomes.
6. Use incremental/idempotent architecture where practical; avoid unnecessary full-history regeneration.
7. Measure runtime and document bottlenecks.

## Priority 6 — Training-eligibility matrix

For each NFL/NCAAF season 2016–2025, calculate:

- target games
- feature rows
- feature-family coverage
- missingness by feature
- quarantined/rejected records
- point-in-time eligibility
- whether the season is suitable for training

Define explicit criteria for TRAINING_ELIGIBLE versus EXCLUDED/PARTIAL.

Do not force all ten seasons into training if early seasons lack sufficient comparable data.

## Priority 7 — Chronological split design

Design, but do not execute model training.

Propose at least:

- development/training seasons
- validation season(s)
- final untouched historical test season
- 2026 forward/live-paper validation

Prefer walk-forward/rolling-origin evaluation over random train/test splits.

No random shuffling across time may be used for final performance claims.

## Priority 8 — Freeze reproducible datasets

Create versioned NFL and NCAAF training-dataset manifests for the eligible historical window containing:

- dataset version
- league
- included/excluded seasons
- feature-set version
- canonical schema version
- source/provenance hashes
- row count
- feature list
- missingness summary
- quarantine/exclusion counts
- point-in-time policy version
- code/git SHA
- generation timestamp

Do not train yet.

## Priority 9 — Validation

Run:

- full unit suite
- ingestion tests
- normalization tests
- provenance tests
- feature tests
- leakage tests
- point-in-time tests
- season-boundary tests
- 2026 exclusion tests
- idempotency tests
- MLB/WNBA regression/import safety tests

Do not weaken assertions to make tests pass.

## Return

1. baseline test results
2. production ledger status and accidental-MLB-write disposition
3. 2016–2025 NFL coverage by dataset/season
4. 2016–2025 NCAAF coverage by dataset/season
5. new datasets ingested and source/licensing status
6. normalized row counts by season
7. feature row counts by season
8. missingness/coverage analysis
9. training-eligibility matrix
10. proposed chronological/walk-forward split
11. frozen dataset manifest/version(s)
12. runtime/performance findings
13. leakage and point-in-time validation results
14. full test results
15. MLB/WNBA regression status
16. files created/modified
17. remaining blockers
18. exact recommendation for the first model-training/backtesting phase

Commit and push completed work to `sportsmodel-pro/sprint-2-architecture`.

STOP before model training, tuning, calibration, Odds API ingestion, bet ranking, or production prediction generation.