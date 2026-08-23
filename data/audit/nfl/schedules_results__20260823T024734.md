# Dataset audit: NFL / schedules_results

- Source: nflverse:schedules/games.csv
- Source URL: https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv
- Trust status: **trusted**
- Generated at: 2026-08-23T02:47:34.457437+00:00
- Rows: 7548
- Columns: 46
- Duplicate rows: 0
- Seasons covered: [1999, 2000, 2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026]
- Timestamp columns found: ['gameday', 'gametime']
- Target columns found: ['home_score', 'away_score', 'result']

## Trust notes

License: CC-BY 4.0. Full history, all seasons, one file. Source: Lee Sharpe's nfldata, maintained by nflverse. Updates automatically during the season.

## POTENTIAL LEAKAGE COLUMNS

These columns must never be used as independent-model features. They may only be joined after model probabilities exist, for market comparison / edge / CLV / ROI evaluation.

- `result`
- `away_moneyline`
- `home_moneyline`
- `spread_line`
- `away_spread_odds`
- `home_spread_odds`
- `total_line`
- `under_odds`
- `over_odds`

## Columns (dtype, missingness %)

| column | dtype | missing % |
| --- | --- | --- |
| game_id | str | 0.0 |
| season | int64 | 0.0 |
| game_type | str | 0.0 |
| week | int64 | 0.0 |
| gameday | str | 0.0 |
| weekday | str | 0.0 |
| gametime | str | 3.43 |
| away_team | str | 0.0 |
| away_score | float64 | 3.6 |
| home_team | str | 0.0 |
| home_score | float64 | 3.6 |
| location | str | 0.0 |
| result | float64 | 3.6 |
| total | float64 | 3.6 |
| overtime | float64 | 3.6 |
| old_game_id | int64 | 0.0 |
| gsis | float64 | 3.6 |
| nfl_detail_id | str | 96.4 |
| pfr | str | 0.0 |
| pff | float64 | 39.53 |
| espn | int64 | 0.0 |
| ftn | float64 | 78.09 |
| away_rest | int64 | 0.0 |
| home_rest | int64 | 0.0 |
| away_moneyline | float64 | 28.37 |
| home_moneyline | float64 | 28.37 |
| spread_line | float64 | 2.12 |
| away_spread_odds | float64 | 28.37 |
| home_spread_odds | float64 | 28.37 |
| total_line | float64 | 2.12 |
| under_odds | float64 | 28.4 |
| over_odds | float64 | 28.4 |
| div_game | int64 | 0.0 |
| roof | str | 0.57 |
| surface | str | 0.58 |
| temp | float64 | 31.03 |
| wind | float64 | 31.03 |
| away_qb_id | str | 3.6 |
| home_qb_id | str | 3.6 |
| away_qb_name | str | 3.6 |
| home_qb_name | str | 3.6 |
| away_coach | str | 0.0 |
| home_coach | str | 0.0 |
| referee | str | 3.62 |
| stadium_id | str | 0.0 |
| stadium | str | 0.0 |

## Team-name samples

- `home_team`: ARI, ATL, BAL, BUF, CAR, CHI, CIN, CLE, DAL, DEN, DET, GB, HOU, IND, JAX
- `away_team`: ARI, ATL, BAL, BUF, CAR, CHI, CIN, CLE, DAL, DEN, DET, GB, HOU, IND, JAX
