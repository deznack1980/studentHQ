# MLB daily pipeline failure: root-cause investigation

`sqlite3.OperationalError: no such table: sportsdata_mlb_historical_games`,
reported blocking `daily_run.py`'s "Build MLB features" step since 2026-08-04.
Investigation only for the root cause; the repair applied is described at the
bottom and is deliberately narrow (no data fabrication).

## Which database should contain this table

`sports_intelligence.db`, the same file the canonical odds/prediction
pipeline uses. Confirmed by reading the code, not assumed: both
`stockmodel/historical_mlb_import.py` (`DB_FILE = "sports_intelligence.db"`)
and `build_mlb_features.py` (`DB_FILE = "sports_intelligence.db"`) hardcode
the identical relative path, and both run with `cwd` = repo root (via
`daily_run.py`'s `subprocess.run(..., cwd=SCRIPT_DIR)`), so they resolve to
the same file. There is no path mismatch.

## What originally populated it

`stockmodel/historical_mlb_import.py` — a **manual, one-off script**, not a
step in `daily_run.py`'s `PIPELINE` list. It:

- requires `SPORTSDATA_API_KEY` (SportsDataIO, a different provider than The
  Odds API used everywhere else in this repo) and raises `ValueError` if unset;
- calls `GET https://api.sportsdata.io/v3/mlb/scores/json/Games/{season}` for
  `SEASONS = [2026]` only — despite the "historical" name, it has only ever
  fetched the current season, one API call per run;
- `CREATE TABLE IF NOT EXISTS sportsdata_mlb_historical_games (...)` then
  `INSERT OR REPLACE`s one row per game, storing the full response as a
  `raw_json` blob column plus a few flattened fields.

Evidence it was actually run once, successfully: `sportsdata_mlb_historical_games.xlsx`
(406KB, tracked in git since the initial commit) has a filesystem mtime of
**2026-06-04 15:36**, and `stockmodel/export_historical_mlb.py` — a second
one-off script — confirms it was produced by
`SELECT * FROM sportsdata_mlb_historical_games` against this same db file.
So the table held real data as of June 4; something removed it before Aug 4.

## Why it's gone now

Nothing in the automated pipeline ever (re)creates this table:

- `database.init_db()` only creates `scans`, `line_snapshots`, `signals`, plus
  whatever `SportsModel/migrations.py` adds (`leagues`, `teams`,
  `provider_events`, `data_ingestion_runs`, `predictions`, `prediction_audit`).
- None of those touch `sportsdata_mlb_historical_games`.

I confirmed the table is absent from `sports_intelligence.db` right now
(`PRAGMA`/`sqlite_master` query), and also checked every other `.db` file in
the repo (`betting_data.db`, `_v2`, `_v3`, `_v4`) — none of them has it either.
The most consistent explanation given the June 4 → Aug 4 gap and the heavy
schema-migration work visible in the git log across that window (six
migrations' worth of `SportsModel/migrations.py` changes) is that
`sports_intelligence.db` was reset/recreated at some point during that work,
which silently drops any table that isn't part of `init_db()`/`apply_migrations()`
— exactly the fate of a table that was only ever populated by a script nobody
runs automatically. I can't pinpoint the exact moment from the repo alone
(no deletion is recorded in git — the db file itself is gitignored, so this
happened entirely outside version control), but the mechanism is clear.

## Does the importer still work?

The script itself is intact: valid syntax, imports cleanly, and its request
shape (`Ocp-Apim-Subscription-Key` header, `/v3/mlb/scores/json/Games/{season}`)
matches SportsDataIO's documented API. **I did not attempt to run it** —
`SPORTSDATA_API_KEY` is not set in this environment, and testing it would mean
either fabricating a request that's guaranteed to fail uninformatively, or
asking for a real credential, which wasn't provided. Whether the underlying
SportsDataIO trial/subscription is still active is unknown and unverifiable
from the repository alone.

## Classification

This is **a missing ingestion step combined with non-durable state** — not a
wrong path, not a stale pip dependency. `historical_mlb_import.py` was always
a manual bootstrap, never part of `daily_run.py`'s `PIPELINE`, so there was
never a mechanism to regenerate the table after any db reset. It's also
**obsolete relative to the architecture built in the two prior sessions**:
`SportsModel/data_pipeline/` (immutable raw store, provenance sidecars,
audit reports, `data_ingestion_runs` logging) is exactly the machinery this
importer should have been using instead of writing a single denormalized
`raw_json` blob table with zero provenance and no leakage/schema audit.

## Should the canonical architecture depend on this table at all?

**No, not in its current form.** `build_mlb_features.py` (and everything
downstream of it in `daily_run.py`: `Generate picks`, `Backtest`,
`Profitability test`, `Edge analysis`, `Walk-forward validate`) depends on a
table that (a) isn't reproducible by any automated step, (b) only ever held
one season's worth of data despite its name, and (c) bypasses the
provenance/audit system now in place for football. Properly fixing MLB
ingestion means porting it onto the same adapter pattern
(`SourceAdapter.fetch()` + `ingest_core.ingest_local_file()`) used for
nflverse/CFBD in this pass — out of scope here since this task is scoped to
football, but worth flagging as the actual long-term fix.

## Repair applied (narrow, no data fabrication)

Per instruction, I did not fabricate or populate historical MLB data to force
the pipeline green — I don't have a working `SPORTSDATA_API_KEY`, and even if
I did, silently backfilling data on your behalf without telling you exactly
what was fetched would be its own trust problem.

What I did change, in `build_mlb_features.py`: it now checks whether
`sportsdata_mlb_historical_games` exists before querying it, and if not, exits
with a clear, actionable message (this file, the importer script, and the
`SPORTSDATA_API_KEY` requirement) instead of letting an opaque
`sqlite3.OperationalError` traceback propagate. It still exits non-zero —
`daily_run.py` should keep halting here, since the downstream MLB steps
genuinely cannot produce valid output without this data; only the failure
mode changed, not whether it fails. Regression tests:
`tests/test_build_mlb_features.py` (missing-table case + happy-path case,
both run the script as a subprocess exactly the way `daily_run.py` does).

## Not done

- The table was not repopulated.
- `daily_run.py`'s pipeline ordering / `stop_on_failure` policy was not
  changed — halting on a genuinely missing required input is the correct
  behavior, not a bug to route around.
- No migration to the new data_pipeline adapter architecture for MLB was
  built — that's a separate, larger piece of work than this investigation.
