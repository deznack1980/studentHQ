# Dataset audit: NCAAF / schedules_results

- Source: cfbfastr:sportsdataverse/cfbfastR-data/schedules/csv/cfb_schedules_2016.csv
- Source URL: https://raw.githubusercontent.com/sportsdataverse/cfbfastR-data/main/schedules/csv/cfb_schedules_2016.csv
- Trust status: **trusted**
- Generated at: 2026-08-23T08:03:27.384765+00:00
- Rows: 1502
- Columns: 31
- Duplicate rows: 0
- Seasons covered: [2016]
- Timestamp columns found: ['start_date']
- Target columns found: ['home_points', 'away_points']

## Trust notes

License: Same sportsdataverse/CFBD-derived ecosystem as nflverse; confirm exact license file before production use. 2016-2025 backfill for the TRAINING_READINESS_10Y phase.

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
| attendance | float64 | 44.61 |
| venue_id | float64 | 0.13 |
| venue | str | 0.13 |
| home_id | int64 | 0.0 |
| home_team | str | 0.0 |
| home_division | str | 0.07 |
| home_conference | str | 0.07 |
| home_points | int64 | 0.0 |
| home_post_win_prob | float64 | 44.61 |
| home_pregame_elo | float64 | 51.86 |
| home_postgame_elo | float64 | 51.93 |
| away_id | int64 | 0.0 |
| away_team | str | 0.0 |
| away_division | str | 0.73 |
| away_conference | str | 0.73 |
| away_points | int64 | 0.0 |
| away_post_win_prob | float64 | 44.61 |
| away_pregame_elo | float64 | 51.73 |
| away_postgame_elo | float64 | 51.93 |
| excitement_index | float64 | 45.67 |
| highlights | str | 61.12 |
| notes | float64 | 100.0 |

## Team-name samples

- `home_team`: Abilene Christian, Air Force, Akron, Alabama, Alabama A&M, Alabama State, Alcorn State, App State, Arizona, Arizona State, Arkansas, Arkansas State, Arkansas-Pine Bluff, Army, Auburn
- `away_team`: Abilene Christian, Air Force, Akron, Alabama, Alabama A&M, Alabama State, Alcorn State, Alderson-Broaddus, App State, Arizona, Arizona State, Arkansas, Arkansas State, Arkansas-Pine Bluff, Army
