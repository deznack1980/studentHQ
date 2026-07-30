"""
Edge analysis: merge pick engine output with backtest outcomes and
produce ROI-by-edge-threshold report + edge_analysis.csv.
"""
import pandas as pd

BET_SIZE = 100
OUTPUT   = "edge_analysis.csv"
SEP      = "=" * 68


def roi_row(label: str, sub: pd.DataFrame) -> dict:
    n = len(sub)
    if n == 0:
        return {"Filter": label, "Bets": 0, "Wins": 0, "Losses": 0,
                "Win%": "---", "Profit": "---", "ROI": "---", "Avg Odds": "---"}
    wins   = int(sub["pick_won"].sum())
    profit = sub["profit"].sum()
    roi    = profit / (n * BET_SIZE)
    return {
        "Filter":    label,
        "Bets":      n,
        "Wins":      wins,
        "Losses":    n - wins,
        "Win%":      f"{wins/n:.1%}",
        "Profit":    f"${profit:+.0f}",
        "ROI":       f"{roi:+.2%}",
        "Avg Odds":  f"{sub['pick_odds'].mean():.0f}",
    }


# ── Load & merge ──────────────────────────────────────────────────────────────
picks = pd.read_csv("mlb_picks.csv")
prof  = pd.read_csv("mlb_profitability_results.csv").drop_duplicates(subset=["date", "matchup"])

df = prof[["date", "matchup", "pick_won", "profit"]].merge(
    picks[[
        "date", "matchup", "pick", "pick_odds",
        "selected_edge", "model_probability", "market_probability",
        "model_home_probability", "market_home_probability",
        "home_edge", "sportsbook_favorite", "market_agreement",
        "confidence_score", "raw_score",
        "home_win_pct", "away_win_pct", "home_run_diff", "away_run_diff",
    ]],
    on=["date", "matchup"],
    how="inner",
)

# ── Task 8: Filtering report by edge threshold ────────────────────────────────
print(f"\n{SEP}")
print("  EDGE FILTERING REPORT")
print(SEP)

filters = [
    ("All picks",    df),
    ("Edge >= 0%",   df[df["selected_edge"] >= 0.00]),
    ("Edge >= 2%",   df[df["selected_edge"] >= 0.02]),
    ("Edge >= 5%",   df[df["selected_edge"] >= 0.05]),
    ("Edge >= 8%",   df[df["selected_edge"] >= 0.08]),
    ("Edge >= 10%",  df[df["selected_edge"] >= 0.10]),
]
rows = [roi_row(lbl, sub) for lbl, sub in filters]
print(pd.DataFrame(rows).set_index("Filter").to_string())

# ── Market agreement vs disagreement ─────────────────────────────────────────
print(f"\n{SEP}")
print("  MARKET AGREEMENT vs DISAGREEMENT")
print(SEP)

agree    = df[df["market_agreement"] == True]
disagree = df[df["market_agreement"] == False]

for label, sub in [("Model agrees with sportsbook", agree),
                   ("Model DISAGREES with sportsbook", disagree)]:
    n = len(sub)
    if n == 0:
        print(f"\n  {label}: 0 bets")
        continue
    wins   = int(sub["pick_won"].sum())
    profit = sub["profit"].sum()
    roi    = profit / (n * BET_SIZE)
    print(f"\n  {label}")
    print(f"    Bets: {n}  |  Win%: {wins/n:.1%}  |  Profit: ${profit:+.0f}"
          f"  |  ROI: {roi:+.2%}  |  Avg Edge: {sub['selected_edge'].mean():.2%}")

print(f"\n  --- Disagreement x Edge Threshold ---")
for thresh in [0.02, 0.05, 0.08, 0.10, 0.15]:
    sub = df[(df["market_agreement"] == False) & (df["selected_edge"] >= thresh)]
    if len(sub) == 0:
        print(f"    Disagree + Edge >= {thresh:.0%}: 0 bets")
        continue
    p = sub["profit"].sum()
    r = p / (len(sub) * BET_SIZE)
    print(f"    Disagree + Edge >= {thresh:.0%}: {len(sub):>4} bets  "
          f"|  Win: {sub['pick_won'].mean():.1%}  |  ROI: {r:+.2%}")

# ── Top 25 edge bets ──────────────────────────────────────────────────────────
print(f"\n{SEP}")
print("  TOP 25 EDGE BETS (by selected_edge)")
print(SEP)

top25 = df.sort_values("selected_edge", ascending=False).head(25)
pd.set_option("display.width", 160)
pd.set_option("display.float_format", "{:.4f}".format)
display_cols = ["matchup", "pick", "model_probability", "market_probability",
                "selected_edge", "pick_odds", "pick_won", "profit"]
print(top25[display_cols].to_string(index=False))

# ── ROI by edge bucket ────────────────────────────────────────────────────────
print(f"\n{SEP}")
print("  ROI BY EDGE BUCKET")
print(SEP)

bucket_edges = [0.00, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 1.00]
bucket_labels = ["0–5%", "5–10%", "10–15%", "15–20%", "20–25%", "25–30%", "30%+"]
rows2 = []
for i, lbl in enumerate(bucket_labels):
    lo, hi = bucket_edges[i], bucket_edges[i + 1]
    sub = df[(df["selected_edge"] >= lo) & (df["selected_edge"] < hi)]
    rows2.append(roi_row(lbl, sub))
print(pd.DataFrame(rows2).set_index("Filter").to_string())

# ── Recommended edge threshold (>= 30 bets) ───────────────────────────────────
print(f"\n{SEP}")
print("  RECOMMENDED EDGE THRESHOLD (minimum 30 bets)")
print(SEP)

best_roi = None
best_thresh = None
best_n = 0

print(f"  {'Threshold':>12}  {'Bets':>6}  {'Win%':>6}  {'Profit':>10}  {'ROI':>8}")
for pct in range(0, 25):
    thresh = pct / 100
    sub = df[df["selected_edge"] >= thresh]
    if len(sub) < 30:
        break
    n = len(sub)
    p = sub["profit"].sum()
    r = p / (n * BET_SIZE)
    w = sub["pick_won"].mean()
    marker = ""
    if best_roi is None or r > best_roi:
        best_roi = r
        best_thresh = thresh
        best_n = n
        marker = "  <<< best"
    print(f"  Edge >= {pct:>3}%  {n:>6}  {w:>5.1%}  ${p:>9.0f}  {r:>7.2%}{marker}")

print(f"\n  RECOMMENDATION: selected_edge >= {best_thresh:.0%}  "
      f"({best_n} bets, {best_roi:+.2%} ROI)")

# ── Save edge_analysis.csv ────────────────────────────────────────────────────
out = df.sort_values("selected_edge", ascending=False)
out.to_csv(OUTPUT, index=False)
print(f"\n  Saved {OUTPUT}  ({len(out)} rows)")
