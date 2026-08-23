# Football chronological / walk-forward split design (proposal only)

Priority 7 deliverable (`docs/TRAINING_READINESS_10Y.md`): **design only, not
executed.** No model has been trained, no split has been materialized into
any file or table. This proposes how a future training/backtesting phase
should partition the frozen 2016-2025 dataset (see
`docs/football_training_eligibility_matrix.md` for what's actually eligible
in that window) plus 2026 as forward validation.

## Governing rule

No random shuffling across time may be used for any performance claim.
Every split boundary is a season (or a set of seasons), never an
individually-shuffled game, so a model is always evaluated only on games
that occurred strictly after every game it was fit on.

## Why walk-forward over a single fixed split

A single fixed train/validation/test split risks the validation and test
windows landing in seasons with very different feature-family coverage (see
the eligibility matrix): efficiency/personnel features are far richer once
play-by-play and personnel sources are ingested for more seasons than the
current single-season-per-family baseline. Walk-forward/rolling-origin
evaluation re-fits across multiple origin points, so a model's reported
performance isn't an artifact of which one season happened to be held out.

## Proposed structure

- **Development/training seasons: 2016-2022 (7 seasons).** The larger,
  earlier block. Used for feature iteration, model selection, and
  hyperparameter search in the next phase -- never for the numbers that get
  reported as final performance.
- **Validation season: 2023.** Held out from all development-phase decisions
  (feature selection, hyperparameters, early stopping). Used to pick a single
  final configuration before it ever sees the test season.
- **Final untouched historical test season: 2024.** Touched only once, by
  the final chosen configuration, at the end of the next phase. Not
  revisited to "fix" a disappointing result -- if the test result is bad,
  the correct response is a new phase with a new test season, not re-running
  against the same one.
- **2025: held in reserve, not assigned a role yet.** Recommended to stay
  unused until the walk-forward re-fit step below reaches it, so there is
  still one genuinely fresh historical season available if 2024's test
  result raises questions that need a second untouched check.
- **2026: forward/live-paper validation only**, per the hard constraint in
  `docs/TRAINING_READINESS_10Y.md`. Never used for training or as a
  backtest test season -- outcomes are compared against predictions only
  after they're known, the same paper-only discipline already applied to
  the MLB pipeline (see project memory: MLB is PAPER ONLY pending a
  positive walk-forward window).

## Walk-forward / rolling-origin evaluation (recommended mechanism)

Rather than one fixed split, re-fit at multiple origins and average:

| Origin (fit through) | Evaluate on |
|---|---|
| end of 2018 | 2019 |
| end of 2019 | 2020 |
| end of 2020 | 2021 |
| end of 2021 | 2022 |
| end of 2022 | 2023 (matches the "validation season" above) |

Each origin's evaluation season is strictly later than every game the model
was fit on for that origin -- no origin ever sees its own evaluation
season's games, directly enforcing the point-in-time contract that's already
built into the feature store (`data_cutoff_at`, `is_visible_before_cutoff`)
one level up, at the split level.

2024 stays outside this rolling loop entirely, reserved as the single final
untouched test, evaluated exactly once by whichever configuration the
walk-forward loop selects.

## NFL vs NCAAF

Run this split design independently per league -- they have different
feature-family coverage profiles (see the eligibility matrix: NCAAF has no
personnel data at all, NFL's efficiency/personnel features are currently
concentrated in fewer seasons than its schedule coverage). A league should
never borrow another league's split boundaries or be evaluated jointly
without an explicit, separately-justified design.

## What this does not do

- No training, tuning, or calibration code was written or run.
- No file materializes these splits yet (e.g. no `train_seasons.json`) --
  that belongs to the next phase, once this design is approved.
- No performance number of any kind is claimed here.
