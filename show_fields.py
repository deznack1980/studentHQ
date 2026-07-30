import sqlite3
import json

conn = sqlite3.connect("sports_intelligence.db")

row = conn.execute("""
SELECT raw_json
FROM sportsdata_mlb_historical_games
LIMIT 1
""").fetchone()

conn.close()

data = json.loads(row[0])

for k, v in data.items():
    print(f"{k}: {v}")