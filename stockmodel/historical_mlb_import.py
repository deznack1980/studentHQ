import os
import json
import sqlite3
import requests
from datetime import datetime

DB_FILE = "sports_intelligence.db"
SPORTSDATA_API_KEY = os.getenv("SPORTSDATA_API_KEY")

BASE_URL = "https://api.sportsdata.io/v3/mlb/scores/json/Games"

SEASONS = [2026]


def fetch_games(season: int):
    if not SPORTSDATA_API_KEY:
        raise ValueError("SPORTSDATA_API_KEY is not set.")

    url = f"{BASE_URL}/{season}"
    headers = {"Ocp-Apim-Subscription-Key": SPORTSDATA_API_KEY}

    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.json()


def create_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sportsdata_mlb_historical_games (
            game_id INTEGER PRIMARY KEY,
            season INTEGER,
            date TEXT,
            status TEXT,
            home_team TEXT,
            away_team TEXT,
            home_team_id INTEGER,
            away_team_id INTEGER,
            stadium TEXT,
            home_score INTEGER,
            away_score INTEGER,
            raw_json TEXT,
            created_at TEXT
        )
    """)
    conn.commit()


def insert_games(conn, games, season):
    inserted = 0

    for game in games:
        game_id = game.get("GameID")
        if not game_id:
            continue

        conn.execute("""
            INSERT OR REPLACE INTO sportsdata_mlb_historical_games (
                game_id, season, date, status,
                home_team, away_team,
                home_team_id, away_team_id,
                stadium, home_score, away_score,
                raw_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            game_id,
            season,
            game.get("Day") or game.get("DateTime"),
            game.get("Status"),
            game.get("HomeTeam"),
            game.get("AwayTeam"),
            game.get("HomeTeamID"),
            game.get("AwayTeamID"),
            game.get("StadiumDetails", {}).get("Name") if game.get("StadiumDetails") else game.get("Stadium"),
            game.get("HomeTeamRuns"),
            game.get("AwayTeamRuns"),
            json.dumps(game),
            datetime.utcnow().isoformat()
        ))

        inserted += 1

    conn.commit()
    return inserted


def main():
    total = 0

    with sqlite3.connect(DB_FILE) as conn:
        create_table(conn)

        for season in SEASONS:
            print(f"Fetching MLB games for {season}...")
            games = fetch_games(season)
            count = insert_games(conn, games, season)
            total += count
            print(f"{season}: {count} games saved")

    print(f"Done. Total games saved: {total}")


if __name__ == "__main__":
    main()