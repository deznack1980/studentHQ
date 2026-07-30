import pandas as pd

INPUT = "mlb_backtest_results.csv"
OUTPUT = "mlb_profitability_results.csv"
BET_SIZE = 100

df = pd.read_csv(INPUT)

def profit_from_american_odds(odds, won):
    if pd.isna(odds):
        return 0

    odds = float(odds)

    if won == 0:
        return -BET_SIZE

    if odds > 0:
        return BET_SIZE * (odds / 100)

    return BET_SIZE * (100 / abs(odds))

def pick_odds(row):
    if row["pick"] == row["home_team"]:
        return row["home_moneyline"]
    return row["away_moneyline"]

df["pick_odds"] = df.apply(pick_odds, axis=1)
df["profit"] = df.apply(lambda r: profit_from_american_odds(r["pick_odds"], r["pick_won"]), axis=1)

total_profit = df["profit"].sum()
roi = total_profit / (len(df) * BET_SIZE)

high_conf = df[df["confidence_score"] >= 25]
high_profit = high_conf["profit"].sum()
high_roi = high_profit / (len(high_conf) * BET_SIZE) if len(high_conf) else 0

df.to_csv(OUTPUT, index=False)

print(f"Total bets: {len(df)}")
print(f"Total profit betting ${BET_SIZE}: ${total_profit:.2f}")
print(f"Overall ROI: {roi:.2%}")
print(f"High-confidence bets: {len(high_conf)}")
print(f"High-confidence profit: ${high_profit:.2f}")
print(f"High-confidence ROI: {high_roi:.2%}")
print(f"Saved: {OUTPUT}")