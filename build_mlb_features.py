import sqlite3
import json
import pandas as pd

DB_FILE = "sports_intelligence.db"
OUTPUT = "mlb_features.csv"

conn = sqlite3.connect(DB_FILE)

rows = conn.execute("""
SELECT raw_json
FROM sportsdata_mlb_historical_games
WHERE status = 'Final'
""").fetchall()

conn.close()

data = []

for row in rows:
    g = json.loads(row[0])

    home_score = g.get("HomeTeamRuns")
    away_score = g.get("AwayTeamRuns")

    if home_score is None or away_score is None:
        continue

    data.append({
        "game_id": g.get("GameID"),
        "date": g.get("Day"),
        "home_team": g.get("HomeTeam"),
        "away_team": g.get("AwayTeam"),
        "home_score": home_score,
        "away_score": away_score,
        "home_win": 1 if home_score > away_score else 0,
        "away_win": 1 if away_score > home_score else 0,
        "home_moneyline": g.get("HomeTeamMoneyLine"),
        "away_moneyline": g.get("AwayTeamMoneyLine"),
        "point_spread": g.get("PointSpread"),
        "over_under": g.get("OverUnder"),
        "home_starting_pitcher": g.get("HomeTeamStartingPitcher"),
        "away_starting_pitcher": g.get("AwayTeamStartingPitcher"),
        "stadium_id": g.get("StadiumID"),
        "forecast_low": g.get("ForecastTempLow"),
        "forecast_high": g.get("ForecastTempHigh"),
        "forecast_wind": g.get("ForecastWindSpeed"),
    })

df = pd.DataFrame(data)
df.to_csv(OUTPUT, index=False)

print(f"Rows created: {len(df)}")
print(f"Columns: {list(df.columns)}")
print(f"Saved: {OUTPUT}")