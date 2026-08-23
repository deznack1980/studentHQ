# Next Engineering Phase — Canonical Normalization + Point-in-Time Reconstruction

Status: APPROVED FOR IMPLEMENTATION

Do **not** begin feature engineering or model training in this phase.
Do **not** call The Odds API or require `ODDS_API_KEY`.

## Objective

Implement the canonical football normalization layer already designed in `docs/canonical_football_schema.md`, backed by the source-agnostic ingestion architecture under `SportsModel/data_pipeline/`.

The governing invariant is:

> A fact may influence a pregame training/inference row only when it was actually knowable at or before the target game's cutoff.

Postgame facts from game G (plays, final scores, game stats, snap counts) may never be used to predict G itself. They become eligible only for strictly later games.

## Required implementation

Create normalization code under `SportsModel/data_pipeline/` for these canonical entities:

- raw_source_files
- teams
- team_aliases
- games
- players
- rosters
- plays
- player_game_stats
- team_game_stats (derived from prior plays; never raw-fabricated)
- snap_counts
- injuries
- depth_charts
- rankings

Every normalized row must retain source lineage to immutable raw data and provenance metadata.

## Game identity decision

Use a canonical, league-qualified deterministic game ID that cannot collide across NFL and NCAAF. Preserve source-native game IDs in a separate field/mapping. The canonical ID should be stable enough to support eventual joins to the prediction ledger without forcing the normalized layer to adopt one provider's ID namespace.

## Point-in-time requirements

Extend the existing `point_in_time.py` guardrail rather than duplicating cutoff logic throughout ETL code.

Requirements:

1. Pregame facts require an explicit `known_at` / `published_at` / equivalent knowability timestamp.
2. Missing or ambiguous knowability timestamps fail closed.
3. Postgame facts require source-game kickoff/finality and are eligible only when source game time is strictly earlier than target game cutoff.
4. No final score, play, game stat, snap count, future ranking, future roster update, future depth-chart update, or future injury update may enter the target game's pregame state.
5. Normalize timestamps to timezone-aware UTC before comparisons.
6. Preserve documented approximations (for example injury week anchoring) as metadata; never present approximated timestamps as exact source timestamps.

## Source-specific normalization

Implement NFL normalization first against the already-ingested nflverse datasets, then NCAAF against the already-ingested cfbfastR/approved sources.

Do not silently discard malformed records. Quarantine them with reason codes and source lineage.

Do not invent unavailable NCAAF injury/ranking records. Missing source classes remain explicit coverage gaps.

## Validation

Add tests for at least:

- deterministic canonical game IDs
- cross-league game-ID collision resistance
- team alias canonicalization
- source lineage retention
- malformed-row quarantine
- UTC timestamp normalization
- missing-known-at fail-closed behavior
- same-game postgame leakage rejection
- future-game leakage rejection
- prior-game historical eligibility
- future injury/depth-chart/ranking rejection
- normalization idempotency
- duplicate prevention

Run the full test suite. Do not weaken existing assertions to make tests pass.

The existing migration/HQ-sync failures must be investigated and classified accurately. If they are caused by current canonical schema/migration code, fix them with additive/idempotent migrations. Do not delete production data or reset the production database.

## Deliverables

At completion report:

1. files created/modified
2. canonical tables/entities implemented
3. NFL normalized row counts by entity
4. NCAAF normalized row counts by entity
5. quarantined row counts/reasons
6. lineage verification results
7. point-in-time tests/results
8. complete test-suite results
9. migration/HQ-sync failure root cause and disposition
10. remaining source coverage gaps
11. exact recommendation for the next phase

STOP after normalization and point-in-time validation. Do not build predictive features and do not train a model.