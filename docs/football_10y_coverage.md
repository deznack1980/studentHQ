# 2016-2025 football dataset coverage matrix (NFL / NCAAF)

Priority 2 deliverable (`docs/TRAINING_READINESS_10Y.md`). Generated against `data/normalized/football.db` after the 2016-2025 ingest + normalize backfill. Every number is queried directly (games/results self-counted; play-by-play, team/player game stats, snap counts joined through `games` by season; rosters/injuries/rankings use their own `season` column; depth charts derives season from its raw source filename, one file per season). `COMPLETE (n)` means n normalized rows exist for that league/season/dataset. `PARTIAL` means the raw file was ingested but zero rows normalized (e.g. a schema/coverage mismatch). `NOT INGESTED` means a raw file was pulled but no normalization path exists for that entity yet (participation: same finding as the prior single-season phase -- the canonical schema has no `participation` table). `UNAVAILABLE` means no source was found at all -- nothing is fabricated to fill a gap.

See `docs/football_training_eligibility_matrix.md` for how this coverage translates into training eligibility, and `data/sources_nflverse.yaml` / `data/sources_cfbfastr.yaml` for exact per-season source URLs and licensing.

## NFL

| Dataset | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|
| games/results | COMPLETE (267) | COMPLETE (267) | COMPLETE (267) | COMPLETE (267) | COMPLETE (269) | COMPLETE (285) | COMPLETE (284) | COMPLETE (285) | COMPLETE (285) | COMPLETE (285) |
| play-by-play | COMPLETE (47651) | COMPLETE (47245) | COMPLETE (47109) | COMPLETE (47260) | COMPLETE (47705) | COMPLETE (49922) | COMPLETE (49434) | COMPLETE (49665) | COMPLETE (49492) | COMPLETE (48771) |
| team game stats | COMPLETE (534) | COMPLETE (534) | COMPLETE (534) | COMPLETE (534) | COMPLETE (538) | COMPLETE (570) | COMPLETE (568) | COMPLETE (570) | COMPLETE (570) | COMPLETE (570) |
| player game stats | COMPLETE (5268) | COMPLETE (5310) | COMPLETE (5274) | COMPLETE (5251) | COMPLETE (5442) | COMPLETE (5688) | COMPLETE (5625) | COMPLETE (5644) | COMPLETE (5590) | PARTIAL (0 normalized -- source ingested but does not cover this season) |
| rosters | COMPLETE (3060) | COMPLETE (3082) | COMPLETE (3141) | COMPLETE (3113) | COMPLETE (3067) | COMPLETE (2960) | COMPLETE (3133) | COMPLETE (3089) | COMPLETE (3215) | COMPLETE (3133) |
| snap counts | COMPLETE (23890) | COMPLETE (23862) | COMPLETE (23877) | COMPLETE (23862) | COMPLETE (24999) | COMPLETE (26468) | COMPLETE (26381) | COMPLETE (26540) | COMPLETE (26615) | COMPLETE (26612) |
| injuries | COMPLETE (5115) | COMPLETE (5103) | COMPLETE (5133) | COMPLETE (5392) | COMPLETE (5661) | COMPLETE (5587) | COMPLETE (5681) | COMPLETE (5599) | COMPLETE (6213) | COMPLETE (6068) |
| depth charts | COMPLETE (35723) | COMPLETE (35777) | COMPLETE (35634) | COMPLETE (35359) | COMPLETE (35092) | COMPLETE (36431) | COMPLETE (36602) | COMPLETE (36208) | COMPLETE (36147) | COMPLETE (570826) |
| participation | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| rankings | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |

## NCAAF

| Dataset | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|
| games/results | COMPLETE (1502) | COMPLETE (1505) | COMPLETE (1511) | COMPLETE (1577) | COMPLETE (563) | COMPLETE (2408) | COMPLETE (3657) | COMPLETE (3734) | COMPLETE (3801) | COMPLETE (3831) |
| play-by-play | COMPLETE (142331) | COMPLETE (142069) | COMPLETE (144952) | COMPLETE (143638) | COMPLETE (91787) | COMPLETE (130658) | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| team game stats | COMPLETE (1632) | COMPLETE (1658) | COMPLETE (1684) | COMPLETE (1694) | COMPLETE (1074) | COMPLETE (1604) | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| player game stats | COMPLETE (16562) | COMPLETE (17133) | COMPLETE (17317) | COMPLETE (17330) | COMPLETE (10522) | COMPLETE (15804) | COMPLETE (26554) | COMPLETE (29551) | COMPLETE (31737) | COMPLETE (33944) |
| rosters | COMPLETE (26840) | COMPLETE (28104) | COMPLETE (29952) | COMPLETE (34840) | COMPLETE (31568) | COMPLETE (35762) | COMPLETE (57372) | COMPLETE (42196) | COMPLETE (45692) | COMPLETE (120288) |
| snap counts | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| injuries | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| depth charts | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| participation | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |
| rankings | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE | UNAVAILABLE |

## Known, documented gaps (not fabricated, not worked around)

- **NCAAF play-by-play stops at 2021.** cfbfastR-data has no 2022-2025 PBP files upstream (confirmed by directly listing the repo) -- 2022-2025 NCAAF play-by-play, team_game_stats (derived from plays), and any efficiency feature relying on them are UNAVAILABLE for those seasons, not partially estimated.
- **NCAAF has no injuries, snap counts, depth charts, participation, or rankings source at all** in this environment (no `CFBD_API_KEY`) -- UNAVAILABLE for every season.
- **NFL has no rankings source** -- there is no formal weekly poll analogous to AP/Coaches for the NFL. UNAVAILABLE by construction, not a missing ingestion.
- **Participation (NFL) is raw-ingested for 2016-2025 but not normalized** -- the canonical schema has no `participation` table yet (same finding as the prior single-season phase, still true). Raw files with full provenance exist at `data/raw/nfl/participation/`, ready for a future normalization pass.
