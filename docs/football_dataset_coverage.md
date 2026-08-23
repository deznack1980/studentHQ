# Football dataset coverage matrix

Generated 2026-08-23 against `data/normalized/football.db` (canonical schema
version 2). Numbers are real, queried directly from the normalized database
after a full rebuild from the currently-ingested raw files — nothing here is
estimated or extrapolated. `UNAVAILABLE` means no source has been found;
`NOT INGESTED` means a source exists (or partially exists) but hasn't been
pulled into `data/raw/` yet.

## NFL

| Data class | Season coverage | Normalized rows | Source | Trust status | License/attribution | Timestamp/knowability quality | Point-in-time suitability |
|---|---|---|---|---|---|---|---|
| Schedules/results | 2000–2026 (1999 present in raw but 100% quarantined — see below) | 7,289 | nflverse-data (`schedules/games.csv`) | trusted | CC-BY 4.0 | `gameday`+`gametime` combined and converted America/New_York→UTC | Good — exact kickoff for 2000+ |
| Play-by-play | 2025 only ingested (source has 1999–2025) | 48,771 | nflverse-data (`pbp/play_by_play_2025.csv`) | trusted | CC-BY 4.0 | Tied to its game's `commence_time`; postgame by construction | Good, historical-facts class only (never same/future game) |
| Rosters | 2025 only ingested (source has 1920–2026) | 3,133 | nflverse-data (`rosters/roster_2025.csv`) | trusted | CC-BY 4.0 | Real per-week granularity confirmed (`week` populated, not a placeholder); `known_at` computed on the fly by the pregame builder as that week's earliest kickoff | Good for 2025; not yet computed into a stored `known_at` column (builder-side approximation, documented in `pregame_builder.py`) |
| Team statistics | 2025 only (derived from the ingested 2025 PBP) | 570 | **Derived** from `plays` — no raw per-team-game-stat file exists from any confirmed source | trusted (inherits from `plays`) | inherits from `plays` | Tied to source game's `commence_time` | Good, historical-facts class only |
| Player statistics | Full history ingested (all seasons in one file) but only resolves against games actually normalized (2000–2026) | 129,171 normalized / 5,299 quarantined | nflverse-data (`player_stats/player_stats.csv`) | trusted | CC-BY 4.0 | Resolved to a game via (season, week, team, opponent) lookup — no direct game_id in source | Good where resolved; unresolved rows correctly quarantined, not guessed |
| Snap counts | 2025 only ingested (source has 2012–2025) | 26,612 | nflverse-data (`snap_counts/snap_counts_2025.csv`) | trusted | CC-BY 4.0 | Tied to source game's `commence_time` | Good, historical-facts class only |
| Injuries | 2025 only ingested (source has 2009–2025) | 6,068 | nflverse-data (`injuries/injuries_2025.csv`) | trusted | CC-BY 4.0 | **Approximated**: no exact report date in source, only `(season, week)`; `known_at` = earliest kickoff of that week (conservative, documented, flagged `known_at_is_approximated=1`) | Acceptable with the approximation; a real per-report date would be strictly better |
| Depth charts | 2025 only ingested (source has 2001–2025) | 554,095 | nflverse-data (`depth_charts/depth_charts_2025.csv`) | trusted | CC-BY 4.0 | **Exact**: source `dt` column is a real per-snapshot timestamp | Best quality of any pregame entity — exact, not approximated |
| Participation | Raw file **is** ingested (`data/raw/nfl/participation/…pbp_participation_2025.csv`, 45,184 rows, 2025 season; source has 2016–2025) but **no normalization path exists** — the canonical schema from the prior phase has no `participation` table, so this raw file has zero normalized rows and isn't reachable through the pregame builder at all | 0 normalized | nflverse-data (`pbp_participation/pbp_participation_2025.csv`) | trusted | CC-BY-SA 4.0 (FTN Data via nflverse — attribution required) | N/A — not normalized | N/A — not normalized |
| Rankings | **UNAVAILABLE** | 0 | none — NFL has no formal weekly poll analogous to AP/Coaches | n/a | n/a | n/a | n/a |

## NCAAF

| Data class | Season coverage | Normalized rows | Source | Trust status | License/attribution | Timestamp/knowability quality | Point-in-time suitability |
|---|---|---|---|---|---|---|---|
| Schedules/results | 2021, 2025 ingested (source has 2001–2025) | 6,239 | cfbfastR-data (`schedules/csv/cfb_schedules_{2021,2025}.csv`) | trusted | sportsdataverse/CFBD-derived; exact license file **not yet independently confirmed** | `start_date` is already UTC (`Z` suffix) — exact | Good |
| Play-by-play | 2021 only (source's most recent available season — **no 2022–2025 PBP exists in this repo at all**) | 130,658 normalized / 6,388 quarantined | cfbfastR-data (`pbp/parquet/play_by_play_2021.parquet`) | trusted | same as above, unconfirmed | Tied to source game's `commence_time` | Good where resolved; the 6,388 quarantined rows are a real cross-file coverage gap in the upstream repo (see disposition below), not a defect |
| Rosters | 2025 only ingested (source has 2004–2025) | 30,072 | cfbfastR-data (`rosters/csv/cfb_rosters_2025.csv`) | trusted | same as above, unconfirmed | **No per-week signal** — season-level only | **Excluded from the pregame builder entirely** — no defensible `known_at` to compute (documented gap, not guessed) |
| Team statistics | 2021, 2025 (derived from ingested PBP/schedules) | 1,604 | **Derived** from `plays` — no raw team-game-stat file exists in this repo (only team metadata: colors/logos) | trusted (inherits) | inherits | Tied to source game's `commence_time` | Good, historical-facts class only |
| Player statistics | 2025 only ingested (source has 2014–2025); this file is **play-level**, not pre-aggregated like nflverse's | 33,944 (aggregated rush/reception/completion yardage per player per game) | cfbfastR-data (`player_stats/csv/player_stats_2025.csv`) | trusted | same as above, unconfirmed | Tied to source game's `commence_time` | Deliberately simplified aggregation (3 stat categories) — a first pass, not exhaustive |
| Snap counts | **UNAVAILABLE** | 0 | no source found in Task A research | n/a | n/a | n/a | n/a |
| Injuries | **UNAVAILABLE** | 0 | no reliable historical source found (confirmed in prior-session research, re-confirmed this pass — no `CFBD_API_KEY`, no free alternative identified) | n/a | n/a | n/a | n/a |
| Depth charts | **UNAVAILABLE** | 0 | no source found | n/a | n/a | n/a | n/a |
| Participation | **UNAVAILABLE** | 0 | no source found | n/a | n/a | n/a | n/a |
| Rankings | **UNAVAILABLE** (investigated this pass, see Priority 2 below) | 0 | none ingested — requires `CFBD_API_KEY`, not available in this environment | n/a | n/a | n/a | n/a |

## Priority 2 — rankings investigation detail

- **No approved rankings source is currently configured or ingested for either league.** `data/sources_cfbfastr.yaml` lists `rankings: []` explicitly (not silently absent).
- The only realistic source identified is the CollegeFootballData.com API's `/rankings` endpoint (AP/Coaches/CFP polls, by week) — it requires `CFBD_API_KEY`, which is not set in this environment and was not requested per the phase's hard stop on requiring API keys.
- **Point-in-time suitability if it were ingested**: CFBD's rankings endpoint returns per-week poll snapshots, which map cleanly to an explicit `published_at`/`known_at` (the week the poll was released) — this would be a *good*, not merely acceptable, point-in-time source, structurally similar to how `depth_charts.dt` already works. The `rankings` table and `normalize_rankings()` function (built in the prior normalization phase, `SportsModel/data_pipeline/normalize/rankings.py`) are ready to receive it without schema changes.
- **A future poll can never leak into an earlier game** with this design — `published_at` is a real, non-approximated timestamp, so the existing `is_visible_before_cutoff` guard applies with no special-casing needed.
- **Disposition: left as an explicit coverage gap**, not synthesized. Nothing was fabricated to fill it.

## NCAAF play-by-play quarantine root cause (investigated this pass)

The 6,388 quarantined NCAAF `plays` rows trace back to exactly **38 distinct
games**, all in week 1 of the 2021 season, all legitimate FBS matchups
(e.g. Louisiana @ Marshall, UTEP @ Fresno State) — not obscure/FCS games.
These 38 games appear in `play_by_play_2021.parquet` but are absent from
`cfb_schedules_2021.csv`, even though that file has 210 other week-1 games.
This is a **cross-file inconsistency in the upstream cfbfastR-data
repository itself** (its own schedules and PBP exports don't fully agree for
early-2021 games) — classified as **source-schema drift / expected
coverage mismatch**, not a normalization defect. No fix was attempted
because there's nothing in this codebase to fix; the rows are correctly
quarantined with full lineage (native game_id preserved) rather than
dropped or force-matched.
