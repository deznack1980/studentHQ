# Dataset audit: NCAAF / schedules_results

- Source: cfbfastr:sportsdataverse/cfbfastR-data/schedules/csv/cfb_schedules_2021.csv
- Source URL: https://raw.githubusercontent.com/sportsdataverse/cfbfastR-data/main/schedules/csv/cfb_schedules_2021.csv
- Trust status: **trusted**
- Generated at: 2026-08-23T03:27:50.395443+00:00
- Rows: 2408
- Columns: 31
- Duplicate rows: 0
- Seasons covered: [2021]
- Timestamp columns found: ['start_date']
- Target columns found: ['home_points', 'away_points']

## Trust notes

License: Same sportsdataverse/CFBD-derived ecosystem as nflverse; confirm exact license file before production use (see data/source_research.md). Added specifically to overlap with play_by_play's most recent available season (2021 -- see the play_by_play entry below) so normalize_plays has real games to link against, instead of only having 2025 schedules against 2021 plays with zero season overlap.

## POTENTIAL LEAKAGE COLUMNS

These columns must never be used as independent-model features. They may only be joined after model probabilities exist, for market comparison / edge / CLV / ROI evaluation.

- `home_post_win_prob`
- `home_postgame_elo`
- `away_post_win_prob`
- `away_postgame_elo`

## Columns (dtype, missingness %)

| column | dtype | missing % |
| --- | --- | --- |
| game_id | int64 | 0.0 |
| season | int64 | 0.0 |
| week | int64 | 0.0 |
| season_type | str | 0.0 |
| start_date | str | 0.0 |
| start_time_tbd | bool | 0.0 |
| completed | bool | 0.0 |
| neutral_site | bool | 0.0 |
| conference_game | bool | 0.0 |
| attendance | float64 | 64.87 |
| venue_id | float64 | 0.12 |
| venue | str | 0.12 |
| home_id | int64 | 0.0 |
| home_team | str | 0.0 |
| home_division | str | 0.21 |
| home_conference | str | 0.21 |
| home_points | int64 | 0.0 |
| home_post_win_prob | float64 | 64.87 |
| home_pregame_elo | float64 | 69.14 |
| home_postgame_elo | float64 | 69.6 |
| away_id | int64 | 0.0 |
| away_team | str | 0.0 |
| away_division | str | 1.5 |
| away_conference | str | 1.5 |
| away_points | int64 | 0.0 |
| away_post_win_prob | float64 | 64.87 |
| away_pregame_elo | float64 | 69.27 |
| away_postgame_elo | float64 | 69.6 |
| excitement_index | float64 | 64.78 |
| highlights | float64 | 100.0 |
| notes | str | 97.84 |

## Team-name samples

- `home_team`: Abilene Christian, Adams State, Air Force, Akron, Alabama, Alabama A&M, Alabama State, Albany State GA, Alcorn State, Alderson-Broaddus, Allen, American International, Angelo State, App State, Arizona
- `away_team`: Abilene Christian, Adams State, Air Force, Akron, Alabama, Alabama A&M, Alabama State, Albany State GA, Alcorn State, Alderson-Broaddus, Allen, American International, Angelo State, App State, Arizona
