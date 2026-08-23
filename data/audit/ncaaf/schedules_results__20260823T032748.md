# Dataset audit: NCAAF / schedules_results

- Source: cfbfastr:sportsdataverse/cfbfastR-data/schedules/csv/cfb_schedules_2025.csv
- Source URL: https://raw.githubusercontent.com/sportsdataverse/cfbfastR-data/main/schedules/csv/cfb_schedules_2025.csv
- Trust status: **trusted**
- Generated at: 2026-08-23T03:27:48.866203+00:00
- Rows: 3831
- Columns: 31
- Duplicate rows: 0
- Seasons covered: [2025]
- Timestamp columns found: ['start_date']
- Target columns found: ['home_points', 'away_points']

## Trust notes

License: Same sportsdataverse/CFBD-derived ecosystem as nflverse; confirm exact license file before production use (see data/source_research.md). 2025 season only in this pass. Full backfill available back to 2001 via schedules/csv/cfb_schedules_{season}.csv.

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
| attendance | float64 | 100.0 |
| venue_id | float64 | 0.18 |
| venue | str | 0.18 |
| home_id | int64 | 0.0 |
| home_team | str | 0.0 |
| home_division | str | 0.42 |
| home_conference | str | 0.42 |
| home_points | float64 | 0.05 |
| home_post_win_prob | float64 | 56.64 |
| home_pregame_elo | float64 | 75.65 |
| home_postgame_elo | float64 | 75.65 |
| away_id | int64 | 0.0 |
| away_team | str | 0.0 |
| away_division | str | 1.2 |
| away_conference | str | 1.2 |
| away_points | float64 | 0.03 |
| away_post_win_prob | float64 | 56.64 |
| away_pregame_elo | float64 | 78.91 |
| away_postgame_elo | float64 | 78.91 |
| excitement_index | float64 | 57.74 |
| highlights | float64 | 100.0 |
| notes | str | 95.77 |

## Team-name samples

- `home_team`: Abilene Christian, Adams State, Adrian, Air Force, Akron, Alabama, Alabama A&M, Alabama State, Albany State GA, Albion, Albright, Alcorn State, Alfred State, Alfred University, Allegheny
- `away_team`: Abilene Christian, Adams State, Adrian, Air Force, Akron, Alabama, Alabama A&M, Alabama State, Albany State GA, Albion, Albright, Alcorn State, Alfred State, Alfred University, Allegheny
