# Legacy ledger conflict: investigation and consolidation plan

Investigation only. Nothing destructive has been done to either module or to
the production database. This documents what exists, why it's risky, and a
safe path to consolidate later, with your approval.

## Two modules named `prediction_ledger`

| | Root `prediction_ledger.py` | `SportsModel/prediction_ledger.py` |
|---|---|---|
| Schema version marker | `SCHEMA_VERSION = "sprint-1-ledger-v1"` | none (versioned via `schema_migrations` table, currently v4) |
| Tables it creates | `model_versions`, `events`, `predictions` (Sprint-1 shape), `results`, `settlements` | Relies on `SportsModel/migrations.py`: `leagues`, `teams`, `provider_events`, `data_ingestion_runs`, `predictions` (canonical shape), `prediction_audit` |
| `predictions` table shape | `prediction_id, event_id, model_version_id, market, selection, point, entry_odds, entry_bookmaker, model_probability, market_probability, edge_pct, signal_tier, first_seen_at, last_seen_at, latest_snapshot_id, observation_count, tracking_status` | `prediction_id, created_at, prediction_time, league_id, event_id, commence_time, home_team, away_team, market, selection, point, model_probability, market_probability, edge_pct, offered_odds, bookmaker, model_name, model_version, feature_version, confidence_score, recommendation, stake_units, is_published, publish_channel, public_slug, rationale, status, result, pnl_units, closing_odds, closing_market_probability, clv_pct, settled_at, provider_event_id, data_mode, source_type, promotion_status, promotion_score, promotion_reason, qualified_at` |
| Promotion lifecycle | none (`tracking_status` only) | `TRACK -> QUALIFIED -> PUBLIC` |

## Who imports which

```
canonical (SportsModel/prediction_ledger.py):
  main.py                    -> evaluate_promotion_gates, record_market_signals
  settle_predictions.py      -> settle_provider_event
  hq_sync.py                 -> performance_summary
  mlb_pick_engine.py         -> Prediction, record_prediction

legacy (root prediction_ledger.py):
  generate_daily_report.py   -> record_predictions   *** still live, see finding below ***
  tests/test_prediction_ledger.py       (tests the legacy module directly)
  tests/test_sprint2_architecture.py    (tests init_prediction_ledger + apply_migrations together)
```

`generate_daily_report.py` is not dead code — it's `daily_run.py`'s
`"Generate daily report"` pipeline step, scheduled 3x/day via
`task_scheduler_setup.txt`. **The legacy module is still actively wired into
the production daily pipeline**, not just leftover from Sprint 1.

## Live bug found while investigating (verified, not yet fixed)

`generate_daily_report.py:319` calls the legacy `record_predictions(DB_FILE, ledger_rows, ...)`
against `sports_intelligence.db` — the same file the canonical pipeline uses.
I confirmed the actual production schema (`PRAGMA table_info(predictions)`
against `sports_intelligence.db`) has **only** the canonical columns; none of
the legacy-only columns (`model_version_id`, `entry_odds`, `entry_bookmaker`,
`signal_tier`, `first_seen_at`, `last_seen_at`, `latest_snapshot_id`,
`tracking_status`) exist.

`record_predictions()` unconditionally calls `init_prediction_ledger()` first,
which does `CREATE TABLE IF NOT EXISTS predictions (...)` (legacy shape) --
a no-op here since `predictions` already exists with the canonical shape --
but it **also creates brand-new `model_versions`, `events`, `results`,
`settlements` tables** (these don't exist yet in the canonical schema, so
`IF NOT EXISTS` lets them through). Then, for every row in `ledger_rows`, it
tries `INSERT INTO predictions (prediction_id, event_id, model_version_id, ...)`
against the canonical table, which has no `model_version_id` column ->
`sqlite3.OperationalError: table predictions has no column named model_version_id`.

**Why this hasn't been noticed yet:** every `daily_run_*.log` I checked
(2026-08-04 through 2026-08-22) shows `fetch_live_games()` returning empty
("No live games found") whenever this step actually ran, so `ledger_rows`
stayed empty and the crashing `INSERT` was never reached. It also currently
never gets this far anyway — `daily_run.py`'s `"Build MLB features"` step has
been failing on every run since at least 2026-08-04 with
`sqlite3.OperationalError: no such table: sportsdata_mlb_historical_games`
and halts the pipeline (`stop_on_failure=True`) before `generate_daily_report.py`
even runs. That second failure is a separate, pre-existing issue outside this
task's scope (Task C is about the ledger conflict specifically) — flagging it
here because it's currently the reason the ledger bug hasn't surfaced yet, not
evidence the ledger bug is safe.

**Net effect if left as-is:** the first time both (a) the MLB-features step is
fixed or bypassed and (b) `fetch_live_games()` returns rows on a day this
script runs, `generate_daily_report.py` will throw, `daily_run.py` will log it
as a non-fatal `FAIL` (`stop_on_failure=False` for this step) and continue,
but it will have already silently created four orphan legacy tables in the
production database first.

## Separately: canonical migrations have their own latent bug

`SportsModel/migrations.py` migration 1 creates `provider_events` with
`FOREIGN KEY event_id REFERENCES events(event_id)`, but no migration ever
creates an `events` table. This doesn't break anything today (SQLite doesn't
validate FK targets at `CREATE TABLE` time, and nothing currently inserts into
`provider_events`), but it means the canonical schema is itself incomplete.
It only surfaces as a crash if the legacy module runs first in a **fresh** db
and creates its own `events` table (wrong shape) ahead of any canonical code
needing one, or in `tests/test_sprint2_architecture.py`, which is why that
test currently fails (see prior session's report). Noted here because it's
adjacent to the same conflict; not fixed in this pass.

## Safest consolidation plan (not executed — needs your approval)

1. **Stop the bleeding first, cheaply:** change `generate_daily_report.py` to
   call `sportsmodel.prediction_ledger.record_prediction`/`record_market_signals`
   (canonical) instead of the legacy `record_predictions`, mapping its
   `ledger_rows` dicts to the canonical `Prediction` dataclass fields
   (`model_name="mlb-edge-model"`, `model_version="frozen-v1"` already map
   directly to `model_name`/`model_version`). This removes the crash risk and
   the orphan-table creation without touching any existing data.
2. **Add the missing `events` table** to `SportsModel/migrations.py` as a new
   additive migration (version 5), so `provider_events`'s FK target actually
   exists and `test_sprint2_architecture.py` can be fixed honestly instead of
   papered over.
3. **Retire the legacy module** once step 1 ships and is verified in a live
   run: delete `prediction_ledger.py` (root), `tests/test_prediction_ledger.py`,
   and `tests/test_sprint2_architecture.py`, or rewrite the latter two against
   the canonical module if their test cases still have unique value (the
   idempotency/duplicate-prediction and settlement-grading test *concepts* are
   good and worth keeping against the canonical module even though the current
   assertions target the legacy schema).
4. **Do not** attempt to migrate any historical rows between the two
   `predictions` shapes — the legacy tables (`model_versions`, `events`,
   `results`, `settlements`) have never successfully held real ledger rows in
   production (the crash always happens on first insert), so there is nothing
   to migrate. Confirm this against your live db before deleting anything,
   since I only checked schema shape, not row counts, and did not modify the
   production db.

None of steps 1–4 have been executed. Recommend approving step 1 first (small,
low-risk, fixes a real live bug) as its own change, independent of the bigger
retirement decision in step 3.
