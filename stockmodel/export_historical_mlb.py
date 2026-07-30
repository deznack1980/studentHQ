import sqlite3
import pandas as pd

DB_FILE = "sports_intelligence.db"
TABLE = "sportsdata_mlb_historical_games"
OUTPUT = "sportsdata_mlb_historical_games.xlsx"

conn = sqlite3.connect(DB_FILE)
df = pd.read_sql_query(f"SELECT * FROM {TABLE}", conn)
conn.close()

df.to_excel(OUTPUT, index=False)

print(f"Rows exported: {len(df)}")
print(f"Excel file: {OUTPUT}")