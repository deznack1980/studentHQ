# NFL / NCAAF historical-data source research

Generated 2026-08-22. Scope: Task A (source discovery, outside Hugging Face) and
Task B (adapter architecture) from the data-acquisition-and-hardening phase.
No model training performed. No sportsbook odds are recommended as predictive
features anywhere below -- odds appear only where a source happens to bundle
them, and those columns are flagged the same way `SportsModel/data_pipeline/audit.py`
already flags leakage columns in the Hugging Face mirrors.

None of the sources below have been ingested yet. This is a research/evaluation
deliverable; ingestion happens in a follow-up phase once you approve which
adapters to build.

## Source matrix

| Source | Data classes | Seasons / depth | Update freq | Access method | Cost | License / terms | Point-in-time suitability | Leakage risk | Reliability |
|---|---|---|---|---|---|---|---|---|---|
| **nflverse-data** (GitHub Releases: `nflverse/nflverse-data`) | NFL schedules/results, play-by-play, rosters, injuries, depth charts, snap counts, participation, player stats | PBP 1999–present; rosters back to 1920; schedules full history | Nightly during season | Direct HTTPS download of published release assets (csv/parquet/rds), no auth, no scraping | Free | Code MIT; most data CC-BY 4.0; FTN-sourced charting/participation (2023+) CC-BY-SA 4.0 (commercial use OK with attribution to "FTN Data via nflverse") | Good, with care: schedules/rosters are safe once published; PBP/snap-counts/participation for a game are inherently postgame and must only feed *prior-game rolling* features, never the target game's own row | Low if used correctly (see leakage note); the data itself contains no sportsbook odds | High — actively maintained, versioned releases, large open-source analytics community depends on it |
| **CollegeFootballData.com (CFBD) API** | NCAAF schedules/results, team stats, rosters, player stats, rankings (AP/Coaches/CFP by week), some play-by-play, betting lines (separate endpoint, not to be used as features) | ~2000s–present depending on endpoint | Live/daily during season | REST + GraphQL API, per-user API key | Free tier: 1,000 calls/month; paid Patreon tiers ($10–$?/mo) for higher quota + GraphQL/live | Key is personal, non-transferable, must not be embedded in public repos/client code, quota overage risks suspension | Good IF historical rankings are pulled *by week* (as published that week), not re-derived from the current/final ranking endpoint | `betting_lines` endpoint exists but is a separate, clearly-named endpoint -- easy to keep out of the feature adapter entirely | Good — actively developed, official CFBD project, has a versioned v2 API |
| **cfbfastR-data** (GitHub Releases/raw: `sportsdataverse/cfbfastR-data`) | NCAAF play-by-play (parquet), 2002–present | 2002–present | Updated alongside CFBD | Direct HTTPS download of published files, no auth | Free | Same sportsdataverse/CFBD-derived ecosystem; treat like nflverse (open, attribution-friendly) — confirm exact license file before production use | Same postgame-PBP caution as nflverse | Low if used correctly | Good — same ecosystem as cfbfastR, actively maintained |
| **SportsDataIO** | NFL (and other leagues) schedules, team/player stats, injuries, depth charts, odds, historical "Replay" of time-stamped data | Multi-year historical, varies by plan | Real-time | REST API, official commercial vendor | Free trial (scrambled/delayed data); Discovery Lab self-serve ~$99–149/mo (next-day delayed); full commercial/real-time needs a sales quote (~$500+/mo) | Standard commercial API license/ToS | Excellent — "Replay" delivers archived, time-stamped data exactly as it happened, which is close to ideal for point-in-time correctness | Includes odds fields by design; must be excluded from the independent-model feature set the same way The Odds API is | High — this repo already has a working precedent (`SPORTSDATA_API_KEY`, `stockmodel/historical_mlb_import.py`) for MLB; the `sportsdataio_code` field already sits in `SportsModel/leagues.py` for every league including NFL/NCAAF |
| **ESPN hidden/unofficial API** (`site.api.espn.com`) | Scores, schedules, some depth-chart/injury data (nflverse itself sources `load_depth_charts()` from ESPN under the hood) | Recent seasons reliably; historical depth inconsistent | Real-time | Undocumented JSON endpoints, no key | Free | No official ToS/SLA; "heavy automated usage may violate ESPN's terms of service"; endpoints can change without notice | Fine for near-real-time snapshots; not a trustworthy historical backbone on its own | Low (no odds) | Medium — fine as a light supplementary/live source, not recommended as a primary historical spine given the lack of any usage guarantee |
| **Pro Football Reference / Sports Reference sites** | Historical stats depth unmatched by any free API | Deep (pre-1999 NFL, full NCAAF history) | N/A | Manual browsing / Stathead exports only | Free (browsing) / Stathead subscription for structured export | **ToS explicitly prohibits** scraping to build tools/datasets and prohibits using their data to train generative AI models without permission; rate-limits enforced (10 req/min on FBref/Stathead, 20/min elsewhere) with temporary bans ("jail") for violators | N/A — excluded | N/A | **Excluded from the pipeline.** Do not scrape this site in violation of its terms, per your instruction. If deep pre-1999 history is ever needed, it would require a licensed Stathead export used manually and outside the automated ingestion pipeline, not an adapter. |
| **Kaggle NFL/NCAAF datasets** | Varies widely by dataset | Varies | Static, one-time snapshots | Kaggle API (requires account/token) | Free | Per-dataset license, often unclear/community-uploaded (same trust profile as the Hugging Face mirrors already audited) | Poor by default — same "unverified until audited" treatment as the HF mirrors | Varies per dataset | Same caveat as HF: do not treat as authoritative just because it downloads successfully. Not prioritized over nflverse/CFBD, which are strictly better-governed for the same data. |

## Recommended primary/fallback per required data class

### NFL

| Data class | Primary | Fallback |
|---|---|---|
| Schedules/results | nflverse-data (`schedules`) | SportsDataIO (if budget approved) |
| Play-by-play | nflverse-data (`pbp`, 1999+) | none needed — this is the canonical open PBP source |
| Team statistics | Derived from nflverse PBP (aggregated, point-in-time safe if computed on prior games only) | SportsDataIO team stats endpoints |
| Rosters | nflverse-data (`rosters`, 1920+) | SportsDataIO |
| Player statistics | nflverse-data (weekly/seasonal player stats) | SportsDataIO |
| Snap counts | nflverse-data (`snap_counts`) | none identified |
| Injuries/availability | nflverse-data (`injuries`, official reports where nflverse has them) | SportsDataIO (has current+historical injury endpoints) |
| Depth charts | nflverse-data (`depth_charts`, ESPN-sourced under the hood) | SportsDataIO |

### NCAAF

| Data class | Primary | Fallback |
|---|---|---|
| Schedules/results | CFBD API | cfbfastR-data (derivable from PBP) |
| Play-by-play | cfbfastR-data (GitHub releases, no API key, 2002+) | CFBD API `/plays` endpoint (counts against quota) |
| Team statistics | CFBD API `/stats` endpoints | Derived from PBP |
| Rosters/player statistics | CFBD API | none strong identified — flag as a gap |
| Rankings/ratings (point-in-time) | CFBD API rankings endpoint, pulled **by week as published**, never the final/current snapshot | none identified |
| Injuries/availability | **Gap.** No free/open, historically-reliable source found. SportsDataIO covers this if budget is approved; otherwise NCAAF injury features may need to be deferred or use manual/current-only ESPN scraping (out of scope as an automated pipeline given ESPN's ToS ambiguity) | SportsDataIO |

**Bottom line:** NFL has a genuinely strong, free, well-governed data stack available (nflverse). NCAAF is workable for schedules/results/PBP/team stats via CFBD + cfbfastR-data, but rosters/player-stats coverage is thinner and injuries/availability is an open gap for both leagues unless SportsDataIO (paid) is approved.

## Task B — data source strategy: Hugging Face as one adapter, not the data layer

Implemented in this pass (code, not just design): `SportsModel/data_pipeline/` was
split so Hugging Face is a thin adapter over a source-agnostic core.

```
  SourceAdapter.fetch(target) -> local file path        (per-source: HF, GitHub-release URL, vendor API, ...)
              |
              v
  ingest_core.ingest_local_file(local_path, target)      (source-agnostic, single choke point)
              |
      +-------+--------+--------+
      v                v        v
  data/raw/...   provenance    data/audit/...
  (immutable)    sidecar json  (json + md report)
              |
              v
     data_ingestion_runs table (existing canonical db)
```

- `SportsModel/data_pipeline/ingest_core.py` — `IngestTarget` (source-agnostic metadata), `SourceAdapter` protocol (`fetch(target) -> Path`), `ingest_local_file()` (raw store + provenance + audit + ingestion-run logging). Nothing here knows about Hugging Face.
- `SportsModel/data_pipeline/hf_ingest.py` — now just resolves an HF repo file to a local path and calls `ingest_local_file`. ~80 lines, HF-specific only.
- Adding nflverse or CFBD later means writing one more small adapter (`fetch()` that does an HTTPS GET to a GitHub release asset, or calls the CFBD REST client) and calling the same `ingest_local_file()` — normalization, point-in-time features, and training all stay identical regardless of which adapter produced the raw file.

This was verified with the existing test suite (`tests/test_data_pipeline.py`, all passing) and a live re-run of `ingest_football_data.py` against the real Hugging Face source to confirm the refactor didn't change behavior.

**Not yet built:** the actual nflverse/CFBD adapters. That's the natural next step once you approve which sources to bring in, per Task A's recommendation above.
