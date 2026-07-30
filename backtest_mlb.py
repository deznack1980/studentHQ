import pandas as pd

INPUT = "mlb_picks.csv"
OUTPUT = "mlb_backtest_results.csv"

df = pd.read_csv(INPUT)

df["home_team"] = df["matchup"].str.split(" @ ").str[1]
df["away_team"] = df["matchup"].str.split(" @ ").str[0]

features = pd.read_csv("mlb_features.csv")

merged = df.merge(
    features[["date", "home_team", "away_team", "home_win", "away_win"]],
    on=["date", "home_team", "away_team"],
    how="left"
)

merged["pick_won"] = (
    ((merged["pick"] == merged["home_team"]) & (merged["home_win"] == 1)) |
    ((merged["pick"] == merged["away_team"]) & (merged["away_win"] == 1))
).astype(int)

overall_win_rate = merged["pick_won"].mean()
total_picks = len(merged)
wins = merged["pick_won"].sum()
losses = total_picks - wins

high_conf = merged[merged["confidence_score"] >= 25]
high_conf_win_rate = high_conf["pick_won"].mean() if len(high_conf) else 0

merged.to_csv(OUTPUT, index=False)

print(f"Total picks: {total_picks}")
print(f"Wins: {wins}")
print(f"Losses: {losses}")
print(f"Overall win rate: {overall_win_rate:.2%}")
print(f"High-confidence picks: {len(high_conf)}")
print(f"High-confidence win rate: {high_conf_win_rate:.2%}")
print(f"Saved: {OUTPUT}")