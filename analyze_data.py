import sqlite3
import csv

DATABASE = "betting_data.db"

conn = sqlite3.connect(DATABASE)
cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM odds")
print("Total odds collected:", cursor.fetchone()[0])

cursor.execute("SELECT COUNT(*) FROM value_bets")
print("Total value bets found:", cursor.fetchone()[0])

cursor.execute("SELECT COUNT(*) FROM arbitrage")
print("Total arbitrage opportunities:", cursor.fetchone()[0])


print("\nTop Value Bets Detected:\n")

cursor.execute("""
SELECT team, sport, MAX(edge), odds, fair_odds, sportsbook  
FROM value_bets
WHERE edge >= 0.03
AND DATE(scan_time) = DATE('now','localtime')
GROUP BY game_id, team
ORDER BY sport,  MAX(edge) DESC
""")

rows = cursor.fetchall()

print("\nTop Value Bets Detected:\n")

current_sport = None

for r in rows:
    team, sport, edge, odds, fair_odds, sportsbook = r

    if sport != current_sport:
        print(f"\n==== {sport.upper()}====")
        current_sport = sport
        
    print(f"{team} | Edge: {edge:.2f}% | Odds: {odds} | Fair: {fair_odds}")

# EXPORT VALUE BETS TO SPREADSHEET
import os
import csv

file_path = os.path.join(os.path.dirname(__file__), "value_bets_report.csv")

with open(file_path, "w", newline="") as file:
    writer = csv.writer(file)

    # Header
    writer.writerow([
        "Team",
        "Sport",
        "Edge %",
        "Market Odds",
        "Fair Odds",
        "Sportsbook"
    ])

    # Data rows
    for r in rows:
        writer.writerow([r[0], r[1], r[2], r[3], r[4], r[5]])

conn.close()



