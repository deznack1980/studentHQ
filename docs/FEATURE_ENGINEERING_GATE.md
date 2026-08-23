# Feature Engineering Gate — Dataset Completeness + Point-in-Time Feature Store

Status: APPROVED FOR IMPLEMENTATION

## Hard stop

Do **not** train, tune, backtest, calibrate, rank bets, call The Odds API, or require `ODDS_API_KEY` in this phase.

Do **not** build predictive features directly from raw nflverse/cfbfastR/CFBD files. All feature inputs must come through the canonical normalized football layer and its source lineage.

## Objective

Convert the completed canonical football normalization layer into a leakage-safe, reproducible pregame dataset/feature-store foundation while closing or explicitly classifying material source-coverage gaps.

The governing invariant remains:

> A value may enter a target game's pregame row only if the underlying fact was actually knowable at or before that game's data cutoff.

This phase is an engineering and data-quality gate, not a modeling phase.

## Priority 1 — Baseline and integrity audit

Before changing feature architecture:

1. Re-run the complete test suite and record the baseline.
2. Inspect `data/normalized/football.db` and report row counts by canonical entity and league where applicable.
3. Classify every current quarantine reason and count.
4. Distinguish expected coverage gaps from normalization defects.
5. Verify every normalized entity retains raw-source lineage/provenance.
6. Preserve `sports_intelligence.db`; do not reset, migrate destructively, or delete production data.

Do not reduce quarantine counts by fabricating values, weakening validation, or silently dropping records.

## Priority 2 — Rankings coverage

The normalization run reported zero ranking records. Investigate before feature construction.

Determine:

- whether an approved rankings source is already configured or ingested
- seasons available
- whether ranking publication/observation timestamps are sufficiently point-in-time safe
- whether poll week/date semantics can be mapped to an explicit `known_at`
- whether rankings can be normalized without using a future poll for an earlier game

If a reliable point-in-time source is unavailable, leave rankings as an explicit coverage gap. Do not synthesize historical rankings.

## Priority 3 — Quarantine disposition

Audit the quarantined records by league, entity, season, and reason code.

For each major class, classify it as one of:

- legitimate malformed/unresolvable source data
- expected historical identity/coverage mismatch
- missing companion dataset
- normalization defect
- source-schema drift

Repair only confirmed engineering defects. Add regression tests for each repaired defect.

Keep legitimate unresolved rows quarantined with lineage.

## Priority 4 — Dataset completeness matrix

Create:

`docs/football_dataset_coverage.md`

For NFL and NCAAF, report season coverage and row counts for:

- schedules/results
- play-by-play
- rosters
- team statistics
- player statistics
- snap counts
- injuries
- depth charts
- participation
- rankings

For unavailable data, state `UNAVAILABLE` or `NOT INGESTED`; do not imply coverage.

Include source, trust status, licensing/attribution status, timestamp/knowability quality, and suitability for point-in-time use.

## Priority 5 — Pregame dataset builder

Implement a source-agnostic pregame dataset builder on top of the normalized database.

The builder must accept at minimum:

- league
- target game ID
- data cutoff timestamp

It must reconstruct only the information that was available by that cutoff.

Separate facts into two eligibility classes:

### Pregame facts
Examples: injury reports, rankings, roster/depth-chart observations.

They require an explicit trustworthy `known_at`, `published_at`, or documented approximation timestamp and must pass the centralized point-in-time guard.

Missing or ambiguous knowability must fail closed.

### Historical/postgame facts
Examples: prior final scores, prior plays, prior game/team/player stats, prior snap counts.

They may be used only when the source game's kickoff/finality is strictly earlier than the target game's cutoff. Same-game outcomes and future-game records are forbidden.

Do not duplicate timestamp eligibility logic throughout the codebase. Extend/reuse `SportsModel/data_pipeline/point_in_time.py`.

## Priority 6 — Feature-store schema, not model features

Define the storage contract for eventual features without selecting or optimizing predictive variables yet.

Create a deterministic schema supporting at least:

- feature_set_version
- league
- target_game_id
- target_team_id where applicable
- opponent_team_id where applicable
- data_cutoff_at
- generated_at
- feature_name
- feature_value
- feature_value_type
- source_entity
- source_record identifiers / lineage reference
- source_known_at or historical eligibility timestamp
- transformation name/version

The architecture must make it possible to reproduce exactly why a feature value existed for a historical prediction.

Do not include target outcomes, closing results, postgame values, sportsbook settlement outcomes, or any information not available at the cutoff.

## Priority 7 — Dataset snapshot/version contract

Design a reproducible training-dataset snapshot manifest containing:

- dataset version
- creation timestamp
- leagues
- seasons
- feature-set version
- canonical schema version
- source file/provenance hashes
- row count
- exclusion/quarantine counts
- cutoff policy version
- code/git commit SHA where available

A future model must be traceable to the exact data snapshot used to train it.

## Priority 8 — Leakage adversarial tests

Add explicit tests proving that the builder rejects:

1. same-game final score
2. same-game play-by-play
3. same-game team/player game stats
4. same-game snap counts
5. future-game records
6. rankings published after cutoff
7. injury updates after cutoff
8. depth-chart updates after cutoff
9. roster observations after cutoff
10. missing/ambiguous `known_at` pregame facts
11. mixed naive/timezone-aware timestamps
12. cross-league game-ID collisions

Also prove that legitimately available prior-game facts and pre-cutoff reports are accepted.

Do not weaken assertions to make tests pass.

## Priority 9 — Reproducibility and idempotency

Prove that running the same dataset build twice against identical normalized inputs produces the same logical rows and identifiers.

No feature/dataset generation step may mutate raw immutable data.

## Deliverables

At completion return:

1. baseline test results
2. normalized entity counts by league
3. quarantine counts and classifications
4. defects repaired
5. rankings investigation and status
6. completed dataset coverage matrix
7. pregame dataset-builder architecture and implementation status
8. feature-store schema
9. dataset snapshot/version contract
10. point-in-time safeguards
11. adversarial leakage test results
12. full test-suite results
13. files created/modified
14. remaining data-coverage blockers
15. exact recommendation for the first feature-engineering phase

## Completion gate

STOP before predictive feature selection, feature importance analysis, model training, hyperparameter tuning, backtesting, calibration, odds ingestion, bet ranking, or production predictions.

The next phase may begin only when this gate demonstrates that historical pregame states are reproducible, lineage-complete, point-in-time safe, and sufficiently characterized for honest model development.
