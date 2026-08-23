# Football Feature Engineering Sprint — NFL/NCAAF Priority

Status: APPROVED FOR IMPLEMENTATION

## Business priority

NFL and NCAAF are the immediate priority. MLB and WNBA remain supported SportsModel leagues and must not be removed, broken, or redesigned out of the shared platform. This sprint is football-first because of the near-term season window.

## Hard constraints

- Do not call The Odds API.
- Do not require `ODDS_API_KEY`.
- Do not train/tune production models yet.
- Do not use sportsbook odds, spreads, totals, closing lines, results, or settlement data as predictive features.
- Do not alter or delete the canonical prediction ledger.
- Do not break MLB/WNBA pipelines.
- All football features must be derived from the canonical normalized layer through the point-in-time-safe pregame builder/feature-store architecture.

## Objective

Implement SportsModel Football Feature Set v1 for NFL and NCAAF, producing reproducible, leakage-safe pregame feature rows suitable for a later chronological training phase.

## Feature families

Implement only features supported by available point-in-time-safe data. Never fabricate missing values as facts.

### Core team form
- games played before cutoff
- rolling win rate (3/5/10 where history permits)
- rolling point differential
- rolling points scored/allowed
- home/away indicators and prior splits where statistically supportable
- rest days / short-rest indicator
- prior-game recency

### Efficiency / play profile
Where play-by-play coverage supports it:
- offensive and defensive yards/play
- success-rate style metrics if derivable without future information
- explosive-play rate using a documented threshold
- turnover rate / turnover margin from prior games
- third-down/red-zone proxies only if source fields are trustworthy and consistently available
- pace / plays per game

Do not label a proxy as EPA unless true EPA fields/formulas are available and validated.

### Personnel / availability
NFL only where current normalized coverage supports it:
- injury burden counts by status
- depth-chart availability counts
- roster continuity proxies
- snap-share / prior participation proxies

NCAAF personnel features must remain absent/NULL when reliable historical point-in-time sources are unavailable.

### Opponent / schedule context
- opponent rolling strength derived only from prior games
- strength-of-schedule proxy based only on opponents' information available before cutoff
- home-field indicator
- days rest differential

Do not use end-of-season ratings to predict earlier games.

## Missingness

For every feature family:
- preserve explicit missingness
- add missingness indicators when useful
- distinguish `not applicable`, `source unavailable`, `insufficient prior games`, and `unknown`
- never convert missing historical facts to zero unless zero is semantically correct

## Feature definitions registry

Create a machine-readable feature registry with, at minimum:
- feature_name
- feature_set_version
- league applicability
- definition
- source entities
- lookback/window
- transformation version
- missingness semantics
- point-in-time rule

Create human-readable documentation at `docs/football_feature_catalog.md`.

## Dataset generation

Generate separate NFL and NCAAF feature datasets. Each target game/team row must include:
- league
- target_game_id
- target_team_id
- opponent_team_id
- kickoff/data_cutoff_at
- feature_set_version
- all v1 feature values
- missingness metadata
- lineage/reproducibility identifiers

Generate one row per team per game so later training can construct home-vs-away differences without losing team-level auditability.

## Season / warmup handling

Features requiring prior history must fail gracefully early in a season.

Document how preseason/previous-season carryover is treated. Default to no cross-season carryover unless explicitly justified and tested.

## Validation

Add tests for:
- same-game exclusion
- future-game exclusion
- rolling-window correctness
- season boundary behavior
- missing-history behavior
- opponent-strength cutoff correctness
- personnel report cutoff correctness
- deterministic feature IDs
- idempotent regeneration
- NFL/NCAAF league isolation
- no sportsbook-derived columns/features
- no target leakage

Run the complete test suite.

## Empirical sanity report

Without training a predictive model, report:
- feature row counts by league/season
- missingness rates by feature
- min/median/max or appropriate distributions
- constant/near-constant features
- obviously malformed/outlier values
- feature coverage differences NFL vs NCAAF

Do not perform feature selection based on target correlation yet.

## Preserve other sports

Add or retain tests confirming MLB and WNBA configuration/pipelines remain importable/operational at the architecture level. Do not spend this sprint rebuilding those models unless required to repair a regression caused by football work.

## Deliverables

Return:
1. baseline test result
2. feature families implemented
3. feature registry/catalog
4. NFL feature rows/seasons
5. NCAAF feature rows/seasons
6. missingness/coverage report
7. leakage safeguards/tests
8. complete test result
9. MLB/WNBA regression status
10. files created/modified
11. blockers/gaps
12. exact recommendation for chronological training/backtest phase

Commit and push completed work to `sportsmodel-pro/sprint-2-architecture`.

STOP before model training, hyperparameter tuning, calibration, live odds ingestion, bet ranking, or publication.