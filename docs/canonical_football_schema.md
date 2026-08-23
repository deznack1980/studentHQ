# Canonical football normalization schema (design only — not built)

Priority 6 deliverable: define the normalized entities games/teams/players/
rosters/team_game_stats/player_game_stats/plays/snap_counts/injuries/
depth_charts/rankings, with lineage back to raw sources and point-in-time
reconstruction as the governing constraint. **No normalization code, no
migration, and no feature engineering was built in this pass** — this is a
schema proposal grounded in the real NFL/NCAAF raw files ingested in
Priorities 4–5, ready for review before implementation.

## The one rule everything else serves

> What information was actually available before kickoff?

Every entity below carries a field that answers "when did this fact become
knowable" (distinct from "when did we happen to download it"). A feature
builder must never join a fact into a training row for game G (kickoff `T`)
unless that fact's own knowability timestamp is `<= T`. Two shapes of this
rule appear, grounded in what the raw nflverse/cfbfastR files actually
contain (checked directly, not assumed):

1. **Fact is itself dated** (injuries, depth charts, rankings, roster
   snapshots): use that date directly.
   - `depth_charts.dt` is an exact timestamp per snapshot (verified: e.g.
     `2026-03-14T07:32:09Z`) — safe, exact cutoff comparison.
   - `injuries` has no exact date column, only `(season, week, game_type)`
     (verified against the real 2025 file). NFL injury reports are
     practically always published Wed–Fri before that week's Sunday games,
     so the safe, conservative point-in-time anchor is **the start of that
     week**, not the game's own kickoff — this is a documented
     approximation, not a fabricated timestamp, and it errs toward
     excluding data rather than leaking it.
   - `rankings` (not yet ingested — no source found without a CFBD API key,
     see `data/sources_cfbfastr.yaml`) would use the poll's own
     `published_at`/week from the CFBD API.
2. **Fact is inherently postgame** (plays, team/player game stats, snap
   counts, final scores): never usable for the game it came from. Usable
   only as an input to a *rolling/lagged* feature about a team's **prior**
   games — i.e., only where the source game's own `commence_time` is
   strictly before the target game's `commence_time`. This is the same rule
   already stated in `SportsModel/training_manifest.py`'s `LEAKAGE_RULES`;
   this schema is what makes it enforceable at the data-model level instead
   of by convention.

## Lineage: every normalized row traces back to a raw file

A new `raw_source_files` table (design only) mirrors the `Provenance`
dataclass already implemented in `SportsModel/data_pipeline/provenance.py`
and the existing `data_ingestion_runs` table, so normalization doesn't
duplicate provenance concepts, it references them:

```sql
CREATE TABLE raw_source_files (
    raw_source_file_id TEXT PRIMARY KEY,      -- matches the provenance sidecar's identity
    source TEXT NOT NULL,                     -- e.g. "nflverse:pbp", "cfbfastr:.../cfb_schedules_2025.csv"
    source_url TEXT NOT NULL,
    league TEXT NOT NULL,
    dataset_type TEXT NOT NULL,
    file_path TEXT NOT NULL,                  -- data/raw/<league>/<dataset_type>/<file>
    retrieved_at TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    trust_status TEXT NOT NULL,               -- unverified | trusted | rejected
    license TEXT,
    ingestion_run_id TEXT REFERENCES data_ingestion_runs(ingestion_run_id)
);
```

Every table below has a `raw_source_file_id` (or, where a normalized row is
assembled from more than one raw file, a join table
`<entity>_source_lineage(entity_id, raw_source_file_id)`), so "why does this
row say what it says" is always answerable down to a specific immutable raw
file, its SHA256, and its trust status.

## Entities

### `teams`
Canonical, stable team identity — deliberately decoupled from the
inconsistent team-name strings already found in the audit reports (e.g.
`spreadspoke_scores.csv`'s `team_home`/`team_away` surfaced "Baltimore
Colts" and "Boston Patriots" as historical franchise names for what are now
the Indianapolis Colts and New England Patriots).

```sql
CREATE TABLE teams (
    team_id TEXT PRIMARY KEY,                 -- canonical, e.g. "NFL-IND", "NCAAF-MICH"
    league_id TEXT NOT NULL,
    current_name TEXT NOT NULL,
    current_abbreviation TEXT,
    conference TEXT, division TEXT,           -- NCAAF: conference only; NFL: both
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE team_aliases (                   -- Phase-3-style canonicalization, not yet built
    alias TEXT NOT NULL,                      -- e.g. "Boston Patriots", "Oakland Raiders"
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    valid_from TEXT, valid_to TEXT,           -- nullable open interval
    source_of_alias TEXT,                     -- which raw file/season used this name
    PRIMARY KEY (alias, team_id)
);
```

### `games`
```sql
CREATE TABLE games (
    game_id TEXT PRIMARY KEY,                 -- canonical, derived (see Open Question below)
    league_id TEXT NOT NULL, season INTEGER NOT NULL, week INTEGER,
    season_type TEXT,                         -- REG | POST (NFL); regular | postseason (NCAAF)
    commence_time TEXT NOT NULL,               -- known well ahead of kickoff -- pregame-safe
    home_team_id TEXT NOT NULL REFERENCES teams(team_id),
    away_team_id TEXT NOT NULL REFERENCES teams(team_id),
    neutral_site INTEGER NOT NULL DEFAULT 0,
    venue TEXT, roof TEXT, surface TEXT,
    home_score INTEGER, away_score INTEGER,   -- NULL until final; postgame once populated
    is_final INTEGER NOT NULL DEFAULT 0,
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);
```
`home_score`/`away_score`/`is_final` are stored on the same row as the
pregame fields for simplicity, but every consumer must treat them as
postgame-only fields — never usable for predicting the row's own game, only
as history once `is_final=1` for a strictly earlier `commence_time`.

### `players`
```sql
CREATE TABLE players (
    player_id TEXT PRIMARY KEY,               -- canonical == gsis_id where available (verified
                                               -- present across nflverse rosters/injuries/depth_charts)
    league_id TEXT NOT NULL,
    full_name TEXT NOT NULL, position TEXT,
    birth_date TEXT, college TEXT,
    espn_id TEXT, pfr_id TEXT, sportradar_id TEXT   -- cross-reference IDs, verified present in rosters
);
```

### `rosters`
Point-in-time team membership, not just a static "current roster."
```sql
CREATE TABLE rosters (
    roster_entry_id TEXT PRIMARY KEY,
    player_id TEXT NOT NULL REFERENCES players(player_id),
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    season INTEGER NOT NULL, week INTEGER,    -- nflverse `weekly_rosters` (not yet ingested) gives
                                               -- week-level granularity; season-level rosters are
                                               -- what was actually ingested in this pass
    status TEXT,                              -- ACT | RES | practice squad, etc.
    jersey_number INTEGER, depth_chart_position TEXT,
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);
```

### `plays`
Verified against the real ingested files: 372 columns (NFL, 2025) / 370
columns (NCAAF, 2021) in the raw PBP. Normalizing every column on day one is
its own project; this table promotes a stable, well-understood core and
keeps a pointer back to the full raw row instead of copying all 370+ columns
into the canonical schema immediately.
```sql
CREATE TABLE plays (
    play_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games(game_id),
    offense_team_id TEXT REFERENCES teams(team_id),
    defense_team_id TEXT REFERENCES teams(team_id),
    quarter INTEGER, time_remaining_sec INTEGER,
    down INTEGER, distance INTEGER, yard_line INTEGER,
    play_type TEXT, yards_gained INTEGER,
    epa REAL, success INTEGER, is_scoring_play INTEGER,
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id),
    raw_row_ref TEXT                          -- pointer (e.g. row index or a source-native play_id)
                                               -- back to the untouched raw file for any column not
                                               -- promoted above
);
```
Postgame by construction (a play only exists once it happened) — usable only
as history for later games, never for the game it belongs to.

### `team_game_stats` / `player_game_stats`
`player_game_stats` has a direct raw source (`player_stats.csv` /
`player_stats_{season}.csv`, both verified ingested). `team_game_stats` does
**not** — confirmed while researching the cfbfastR-data repo (only team
metadata exists, colors/logos, no team-game-level stat file) and the same is
true for nflverse (no dedicated team-game-stats release). Both are proposed
as derived tables, computed from `plays` in a later phase, not raw-ingested.
```sql
CREATE TABLE player_game_stats (
    player_game_stat_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games(game_id),
    player_id TEXT NOT NULL REFERENCES players(player_id),
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    passing_yards INTEGER, rushing_yards INTEGER, receiving_yards INTEGER,
    passing_tds INTEGER, rushing_tds INTEGER, receiving_tds INTEGER,
    -- ... remaining raw columns follow the same promote-what's-stable pattern as `plays`
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);

CREATE TABLE team_game_stats (                -- DERIVED, not raw-ingested; computed from `plays`
    team_game_stat_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games(game_id),
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    is_home INTEGER NOT NULL,
    total_yards INTEGER, epa_per_play REAL, success_rate REAL,
    turnovers INTEGER, explosive_play_rate REAL,
    computed_from_plays_through TEXT          -- lineage to the `plays` rows used, not a raw file
);
```

### `snap_counts`
```sql
CREATE TABLE snap_counts (
    snap_count_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games(game_id),
    player_id TEXT NOT NULL REFERENCES players(player_id),
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    offense_snaps INTEGER, offense_pct REAL,
    defense_snaps INTEGER, defense_pct REAL,
    st_snaps INTEGER, st_pct REAL,
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);
```
Postgame by construction, same rule as `plays`.

### `injuries`
```sql
CREATE TABLE injuries (
    injury_report_id TEXT PRIMARY KEY,
    player_id TEXT NOT NULL REFERENCES players(player_id),
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    season INTEGER NOT NULL, week INTEGER NOT NULL, game_type TEXT,
    report_status TEXT, practice_status TEXT,
    primary_injury TEXT, secondary_injury TEXT,
    known_at TEXT NOT NULL,                   -- approximated as start-of-week (see rule 1 above);
                                               -- always <= that week's own games' commence_time
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);
```

### `depth_charts`
```sql
CREATE TABLE depth_charts (
    depth_chart_entry_id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    player_id TEXT REFERENCES players(player_id),
    position_group TEXT, position_slot TEXT, depth_rank INTEGER,
    known_at TEXT NOT NULL,                   -- verified: raw `dt` column is an exact timestamp
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);
```

### `rankings`
```sql
CREATE TABLE rankings (
    ranking_id TEXT PRIMARY KEY,
    league_id TEXT NOT NULL, poll_name TEXT NOT NULL,   -- AP | Coaches | CFP
    season INTEGER NOT NULL, week INTEGER NOT NULL,
    team_id TEXT NOT NULL REFERENCES teams(team_id),
    rank INTEGER, points REAL, first_place_votes INTEGER,
    published_at TEXT NOT NULL,               -- the actual poll release date, not derived/guessed
    raw_source_file_id TEXT NOT NULL REFERENCES raw_source_files(raw_source_file_id)
);
```
**Not populated in this pass** — no source found without `CFBD_API_KEY` (see
`data/sources_cfbfastr.yaml`, `rankings: []`, explicit and undocumented by
design, not backfilled from a "current" endpoint that would silently leak
the final-season ranking into every week's features).

## Open question deliberately left for implementation time, not decided here

Canonical `game_id` construction: nflverse's own `game_id` (e.g.
`2025_01_BUF_MIA`) is convenient but not guaranteed stable/collision-free
across the NFL+NCAAF combined schema this system already uses elsewhere
(`SportsModel/prediction_ledger.py` builds `event_id` via
`hashlib.sha256(f"{league}::{game_key}")` — see `mlb_pick_engine.py`'s
`build_event_id`). Whether normalized `games.game_id` should match that
existing convention (for eventual joins against the live prediction ledger)
or be source-native is a real decision, not resolved in this design pass.

## What this design does NOT do

- No SQL above has been executed. No migration was added to
  `SportsModel/migrations.py`.
- No ETL/normalization code was written.
- No feature engineering, no training examples, no model.
