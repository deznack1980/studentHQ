# Dataset audit: NFL / schedules_results

- Source: huggingface:tuxmx/nfl_bets_scores
- Source URL: https://huggingface.co/datasets/tuxmx/nfl_bets_scores
- Trust status: **unverified**
- Generated at: 2026-08-23T02:20:38.226494+00:00
- Rows: 13788
- Columns: 17
- Duplicate rows: 0
- Seasons covered: [1966, 1967, 1968, 1969, 1970, 1971, 1972, 1973, 1974, 1975, 1976, 1977, 1978, 1979, 1980, 1981, 1982, 1983, 1984, 1985, 1986, 1987, 1988, 1989, 1990, 1991, 1992, 1993, 1994, 1995, 1996, 1997, 1998, 1999, 2000, 2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2009, 2010, 2011, 2012, 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023]
- Timestamp columns found: ['schedule_date']
- Target columns found: ['score_home', 'score_away']

## Trust notes

Mirror of the community "spreadspoke" NFL scores/odds dataset (1966-present). No README/license on the HF repo; uploader not verified. Carries sportsbook odds/weather columns (team_favorite_id, spread_favorite, over_under_line) -- these must NEVER be used as independent-model features, only joined after model probabilities exist, per the leakage rules in training_manifest.py.


## POTENTIAL LEAKAGE COLUMNS

These columns must never be used as independent-model features. They may only be joined after model probabilities exist, for market comparison / edge / CLV / ROI evaluation.

- `team_favorite_id`
- `spread_favorite`
- `over_under_line`

## Columns (dtype, missingness %)

| column | dtype | missing % |
| --- | --- | --- |
| schedule_date | str | 0.0 |
| schedule_season | int64 | 0.0 |
| schedule_week | str | 0.0 |
| schedule_playoff | bool | 0.0 |
| team_home | str | 0.0 |
| score_home | float64 | 1.73 |
| score_away | float64 | 1.73 |
| team_away | str | 0.0 |
| team_favorite_id | str | 19.71 |
| spread_favorite | float64 | 19.71 |
| over_under_line | str | 19.79 |
| stadium | str | 0.0 |
| stadium_neutral | bool | 0.0 |
| weather_temperature | float64 | 9.99 |
| weather_wind_mph | float64 | 10.11 |
| weather_humidity | float64 | 38.58 |
| weather_detail | str | 78.1 |

## Team-name samples

- `team_home`: Arizona Cardinals, Atlanta Falcons, Baltimore Colts, Baltimore Ravens, Boston Patriots, Buffalo Bills, Carolina Panthers, Chicago Bears, Cincinnati Bengals, Cleveland Browns, Dallas Cowboys, Denver Broncos, Detroit Lions, Green Bay Packers, Houston Oilers
- `team_away`: Arizona Cardinals, Atlanta Falcons, Baltimore Colts, Baltimore Ravens, Boston Patriots, Buffalo Bills, Carolina Panthers, Chicago Bears, Cincinnati Bengals, Cleveland Browns, Dallas Cowboys, Denver Broncos, Detroit Lions, Green Bay Packers, Houston Oilers
- `team_favorite_id`: ARI, ATL, BAL, BUF, CAR, CHI, CIN, CLE, DAL, DEN, DET, GB, HOU, IND, JAX
