"""
Walk-forward validation for SportsModel.
Model formula is FROZEN — identical to mlb_pick_engine.py.
Team stats are rebuilt from training-period data only.
"""
import math
import sys
import pandas as pd

# ── Frozen model constants (DO NOT MODIFY) ────────────────────────────────────
HOME_FIELD_ADVANTAGE = 3.0
SCORE_SCALE          = 15.0
BET_SIZE             = 100


def implied_prob(odds: float) -> float:
    if odds < 0:
        return abs(odds) / (abs(odds) + 100)
    return 100 / (odds + 100)


def score_to_prob(score: float) -> float:
    return 1.0 / (1.0 + math.exp(-score / SCORE_SCALE))


# ── Data helpers ──────────────────────────────────────────────────────────────
def add_game_key(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["_date_only"] = pd.to_datetime(df["date"]).dt.date.astype(str)
    df["game_key"]   = df["_date_only"] + "_" + df["away_team"] + "@" + df["home_team"]
    return df


def dedup(df: pd.DataFrame) -> pd.DataFrame:
    col = "game_id" if "game_id" in df.columns else "date"
    return (df.sort_values(col, ascending=False)
              .drop_duplicates(subset="game_key", keep="first"))


def build_team_stats(games: pd.DataFrame) -> dict:
    stats = {}
    all_teams = sorted(set(games["home_team"]) | set(games["away_team"]))
    for team in all_teams:
        h = games[games["home_team"] == team]
        a = games[games["away_team"] == team]
        n = len(h) + len(a)
        if n == 0:
            continue
        wins = int(h["home_win"].sum()) + int(a["away_win"].sum())
        rf   = h["home_score"].sum() + a["away_score"].sum()
        ra   = h["away_score"].sum() + a["home_score"].sum()
        stats[team] = {
            "win_pct":  wins / n,
            "run_diff": (rf - ra) / n,
            "games":    n,
        }
    return stats


def generate_picks(test: pd.DataFrame, stats: dict, window_label: str) -> pd.DataFrame:
    rows = []
    skipped = 0
    for _, row in test.iterrows():
        home = row["home_team"]
        away = row["away_team"]

        # Use league-average defaults for teams not seen in training
        h = stats.get(home, {"win_pct": 0.500, "run_diff": 0.0})
        a = stats.get(away, {"win_pct": 0.500, "run_diff": 0.0})
        new_team = home not in stats or away not in stats

        # STEP 1 — model score (frozen formula)
        raw_score = (
            (h["win_pct"] - a["win_pct"]) * 50
            + (h["run_diff"] - a["run_diff"]) * 10
            + HOME_FIELD_ADVANTAGE
        )

        # STEP 2 — model probability
        model_home_prob = score_to_prob(raw_score)
        model_away_prob = 1.0 - model_home_prob

        # STEPS 3-4 — vig-removed market probability
        home_ml = float(row["home_moneyline"])
        away_ml = float(row["away_moneyline"])
        h_imp   = implied_prob(home_ml)
        a_imp   = implied_prob(away_ml)
        total   = h_imp + a_imp
        market_home_prob = h_imp / total
        market_away_prob = a_imp / total

        # STEP 5 — edge
        home_edge = model_home_prob - market_home_prob
        away_edge = model_away_prob - market_away_prob

        # STEP 6 — pick
        if home_edge >= away_edge:
            pick, selected_edge = home, home_edge
            model_prob, market_prob, pick_ml = model_home_prob, market_home_prob, home_ml
        else:
            pick, selected_edge = away, away_edge
            model_prob, market_prob, pick_ml = model_away_prob, market_away_prob, away_ml

        sportsbook_fav   = home if home_ml < 0 else away
        market_agreement = pick == sportsbook_fav

        # Outcome
        pick_won = int(
            (pick == home and row["home_win"] == 1) or
            (pick == away and row["away_win"] == 1)
        )
        if pick_won:
            profit = BET_SIZE * (pick_ml / 100) if pick_ml > 0 else BET_SIZE * (100 / abs(pick_ml))
        else:
            profit = -BET_SIZE

        rows.append({
            "window":            window_label,
            "game_key":          row["game_key"],
            "date":              row["date"],
            "matchup":           f"{away} @ {home}",
            "pick":              pick,
            "pick_won":          pick_won,
            "profit":            round(profit, 4),
            "selected_edge":     round(selected_edge, 4),
            "model_probability": round(model_prob, 4),
            "market_probability":round(market_prob, 4),
            "market_agreement":  market_agreement,
            "pick_odds":         pick_ml,
            "raw_score":         round(raw_score, 3),
            "new_team_flag":     new_team,
            "home_train_games":  stats.get(home, {}).get("games", 0),
            "away_train_games":  stats.get(away, {}).get("games", 0),
        })

    return pd.DataFrame(rows)


# ── Reporting helpers ─────────────────────────────────────────────────────────
SEP = "=" * 68

def roi_row(label: str, sub: pd.DataFrame) -> dict:
    n = len(sub)
    if n == 0:
        return {"Filter": label, "Bets": 0, "Wins": 0, "Losses": 0,
                "Win%": "---", "Profit": "---", "ROI": "---", "Avg Odds": "---"}
    wins   = int(sub["pick_won"].sum())
    profit = sub["profit"].sum()
    roi    = profit / (n * BET_SIZE)
    return {
        "Filter":   label,
        "Bets":     n,
        "Wins":     wins,
        "Losses":   n - wins,
        "Win%":     f"{wins/n:.1%}",
        "Profit":   f"${profit:+.0f}",
        "ROI":      f"{roi:+.2%}",
        "Avg Odds": f"{sub['pick_odds'].mean():.0f}",
    }


def run_filters(picks: pd.DataFrame, window: str) -> list[dict]:
    filters = [
        ("A) All picks",                   picks),
        ("B) Edge >= 15%",                 picks[picks["selected_edge"] >= 0.15]),
        ("C) Edge >= 20%",                 picks[picks["selected_edge"] >= 0.20]),
        ("D) Edge >= 24%",                 picks[picks["selected_edge"] >= 0.24]),
        ("E) Disagree (any edge)",         picks[~picks["market_agreement"]]),
        ("F) Disagree + Edge >= 15%",      picks[~picks["market_agreement"] & (picks["selected_edge"] >= 0.15)]),
    ]
    rows = []
    for label, sub in filters:
        r = roi_row(label, sub)
        r["Window"] = window
        rows.append(r)
    return rows


def print_window(picks: pd.DataFrame, window: str, train_desc: str, test_desc: str):
    print(f"\n{SEP}")
    print(f"  {window}")
    print(f"  Train: {train_desc}  |  Test: {test_desc}")
    print(f"  Test games: {len(picks)}  |  New-team flags: {picks['new_team_flag'].sum()}")
    print(SEP)
    rows  = run_filters(picks, window)
    table = pd.DataFrame(rows).drop(columns="Window").set_index("Filter")
    print(table.to_string())


# ── Load & prepare full dataset ───────────────────────────────────────────────
raw = pd.read_csv("mlb_features.csv")

# Only games with complete data (outcomes + moneylines)
complete = raw[
    raw["home_moneyline"].notna()
    & raw["away_moneyline"].notna()
    & raw["home_score"].notna()
    & raw["away_score"].notna()
].copy()

complete = add_game_key(complete)
complete["month"] = pd.to_datetime(complete["date"]).dt.month

# Counts per month (for transparency)
print(f"\n{SEP}")
print("  WALK-FORWARD VALIDATION  —  SportsModel")
print(f"  Model formula: FROZEN (mlb_pick_engine.py constants unchanged)")
print(SEP)
print("\n  Complete games available by month:")
for mo, name in [(3,"March"),(4,"April"),(5,"May"),(6,"June")]:
    n = len(complete[complete["month"] == mo])
    print(f"    {name:6}: {n:4} raw rows")

all_window_rows  = []
all_picks_frames = []

# ── WINDOW 1: Train Mar-Apr, Test May ────────────────────────────────────────
train1_raw  = complete[complete["month"].isin([3, 4])].copy()
train1      = dedup(train1_raw)
stats1      = build_team_stats(train1)

test1_raw   = complete[complete["month"] == 5].copy()
test1       = dedup(test1_raw)

picks1      = generate_picks(test1, stats1, "Window 1: May")
print_window(picks1, "WINDOW 1", "March + April", "May")
all_window_rows  += run_filters(picks1, "Window 1 (May test)")
all_picks_frames.append(picks1)

# ── WINDOW 2: Train Mar-Apr-May, Test June ────────────────────────────────────
train2_raw  = complete[complete["month"].isin([3, 4, 5])].copy()
train2      = dedup(train2_raw)
stats2      = build_team_stats(train2)

test2_raw   = complete[complete["month"] == 6].copy()
test2       = dedup(test2_raw)

picks2      = generate_picks(test2, stats2, "Window 2: June")
print_window(picks2, "WINDOW 2", "March + April + May", "June")
all_window_rows  += run_filters(picks2, "Window 2 (June test)")
all_picks_frames.append(picks2)

# ── Side-by-side comparison ───────────────────────────────────────────────────
print(f"\n{SEP}")
print("  SIDE-BY-SIDE COMPARISON")
print(SEP)

summary = pd.DataFrame(all_window_rows)
pd.set_option("display.width", 130)
print(summary[["Window","Filter","Bets","Win%","Profit","ROI"]].to_string(index=False))

# ── Q5: Best filter with >= 50 bets (Window 1 only — Window 2 too small) ─────
print(f"\n{SEP}")
print("  Q5: BEST FILTER WITH >= 50 BETS (Window 1, May test)")
print(SEP)

best_roi = None; best_label = None
print(f"  {'Filter':<42}  {'Bets':>5}  {'Win%':>6}  {'Profit':>9}  {'ROI':>8}")

candidates = [
    ("All picks",                    picks1),
    ("Edge >= 10%",                  picks1[picks1["selected_edge"] >= 0.10]),
    ("Edge >= 15%",                  picks1[picks1["selected_edge"] >= 0.15]),
    ("Edge >= 20%",                  picks1[picks1["selected_edge"] >= 0.20]),
    ("Edge >= 24%",                  picks1[picks1["selected_edge"] >= 0.24]),
    ("Disagree (any edge)",          picks1[~picks1["market_agreement"]]),
    ("Disagree + Edge >= 10%",       picks1[~picks1["market_agreement"] & (picks1["selected_edge"] >= 0.10)]),
    ("Disagree + Edge >= 15%",       picks1[~picks1["market_agreement"] & (picks1["selected_edge"] >= 0.15)]),
    ("Disagree + Edge >= 20%",       picks1[~picks1["market_agreement"] & (picks1["selected_edge"] >= 0.20)]),
]

for label, sub in candidates:
    n = len(sub)
    if n < 50:
        print(f"  {label:<42}  {n:>5}  (< 50 bets, skip)")
        continue
    wins   = int(sub["pick_won"].sum())
    profit = sub["profit"].sum()
    roi    = profit / (n * BET_SIZE)
    marker = ""
    if best_roi is None or roi > best_roi:
        best_roi = roi; best_label = label
        marker = "  <<< best"
    print(f"  {label:<42}  {n:>5}  {wins/n:>5.1%}  ${profit:>8.0f}  {roi:>7.2%}{marker}")

print(f"\n  BEST (>= 50 bets): {best_label}  ->  {best_roi:+.2%} ROI")

# ── Summary answers ───────────────────────────────────────────────────────────
print(f"\n{SEP}")
print("  VALIDATION QUESTIONS — ANSWERS")
print(SEP)

def window_roi(picks, mask=None):
    sub = picks if mask is None else picks[mask]
    if len(sub) == 0: return float("nan"), 0
    return sub["profit"].sum() / (len(sub) * BET_SIZE), len(sub)

w1_all_roi,   w1_n   = window_roi(picks1)
w2_all_roi,   w2_n   = window_roi(picks2)
w1_dis_roi,   w1_dn  = window_roi(picks1, ~picks1["market_agreement"])
w2_dis_roi,   w2_dn  = window_roi(picks2, ~picks2["market_agreement"])
w1_e15_roi,   w1_e15 = window_roi(picks1, ~picks1["market_agreement"] & (picks1["selected_edge"] >= 0.15))
w2_e15_roi,   w2_e15 = window_roi(picks2, ~picks2["market_agreement"] & (picks2["selected_edge"] >= 0.15))

def yesno(val): return "YES" if val > 0 else "NO"

print(f"""
  Q1. Does ROI remain positive?
      Window 1 (May)  — All picks:  {w1_all_roi:+.2%}  [{yesno(w1_all_roi)}]
      Window 2 (June) — All picks:  {w2_all_roi:+.2%}  [{yesno(w2_all_roi)}]

  Q2. Does edge filtering improve ROI?
      W1 all={w1_all_roi:+.2%}  vs  W1 disagree+edge15%={w1_e15_roi:+.2%} ({w1_e15} bets)  [{yesno(w1_e15_roi - w1_all_roi)} improvement]
      W2 all={w2_all_roi:+.2%}  vs  W2 disagree+edge15%={w2_e15_roi:+.2%} ({w2_e15} bets)  [{yesno(w2_e15_roi - w2_all_roi)} improvement]

  Q3. Does disagreement remain profitable?
      Window 1 disagree: {w1_dis_roi:+.2%}  ({w1_dn} bets)  [{yesno(w1_dis_roi)}]
      Window 2 disagree: {w2_dis_roi:+.2%}  ({w2_dn} bets)  [{yesno(w2_dis_roi)}]

  Q4. Which production filter survives out-of-sample?
      See side-by-side comparison above. Filters positive in BOTH windows
      are the candidates for paper trading.

  Q5. Best filter with >= 50 bets:  {best_label}  ({best_roi:+.2%})

  Q6. Stable enough for paper trading?
      Decision based on Q1-Q5 above — see recommendations below.
""")

# ── Recommendations ───────────────────────────────────────────────────────────
print(f"{SEP}")
print("  RECOMMENDATIONS")
print(SEP)

both_positive = []
for r in all_window_rows:
    roi_val = float(r["ROI"].rstrip("%").replace("+",""))
    if roi_val > 0:
        both_positive.append((r["Window"], r["Filter"], r["Bets"], r["ROI"]))

# find filters positive in both windows
from collections import defaultdict
filter_results = defaultdict(dict)
for r in all_window_rows:
    roi_val = float(r["ROI"].rstrip("%").replace("+",""))
    filter_results[r["Filter"]][r["Window"]] = (roi_val, int(r["Bets"]))

print("\n  Filters positive in BOTH windows:")
both_positive_filters = []
for flt, windows in filter_results.items():
    vals = list(windows.values())
    if len(vals) == 2 and all(v[0] > 0 for v in vals):
        avg_roi = sum(v[0] for v in vals) / 2
        both_positive_filters.append((flt, avg_roi, vals))
        bets = [v[1] for v in vals]
        print(f"    {flt:<38}  avg ROI: {avg_roi:+.2f}%  bets: {bets}")

if not both_positive_filters:
    print("    None — no filter is positive in both windows.")
    print("    Model needs further tuning before paper trading.")
else:
    best_flt = max(both_positive_filters, key=lambda x: x[1])
    print(f"\n  RECOMMENDED PRODUCTION FILTER: {best_flt[0]}")
    print(f"  Average out-of-sample ROI: {best_flt[1]:+.2f}%")

# ── Save walk_forward_results.csv ─────────────────────────────────────────────
all_picks = pd.concat(all_picks_frames, ignore_index=True)
all_picks.to_csv("walk_forward_results.csv", index=False)

summary_out = pd.DataFrame(all_window_rows)
summary_out.to_csv("walk_forward_summary.csv", index=False)

print(f"\n  Saved walk_forward_results.csv    ({len(all_picks)} game rows)")
print(f"  Saved walk_forward_summary.csv    ({len(summary_out)} filter rows)")
