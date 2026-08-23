"""
Generate daily_report.csv for SportsModel.

Two data sources combined:
  1. mlb_features.csv  ->  season team stats (win_pct, run_diff)
  2. sports_intelligence.db line_snapshots  ->  today's scheduled games + live odds

Applies the FROZEN edge framework and tags each pick with a recommendation.
If no live games are found (no fresh scan), falls back to top edge picks from
edge_analysis.csv so the report is never empty.
"""
import math
import sqlite3
import shutil
from datetime import datetime, date
from pathlib import Path

import pandas as pd

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.migrations import apply_migrations
from sportsmodel.prediction_ledger import Prediction, record_prediction

# ── Config ────────────────────────────────────────────────────────────────────
DB_FILE           = "sports_intelligence.db"
FEATURES_CSV      = "mlb_features.csv"
EDGE_ANALYSIS_CSV = "edge_analysis.csv"
VALIDATION_CSV    = "walk_forward_summary.csv"
DAILY_REPORT_DIR  = Path("daily_reports")
OUTPUT_CSV        = "daily_report.csv"
TOP_FALLBACK      = 30       # rows to show from edge_analysis if no live games

# ── Frozen model constants (DO NOT MODIFY) ────────────────────────────────────
HOME_FIELD_ADVANTAGE = 3.0
SCORE_SCALE          = 15.0

# ── MLB full name -> mlb_features.csv abbreviation ───────────────────────────
MLB_TEAM_MAP = {
    "Arizona Diamondbacks":  "ARI",
    "Atlanta Braves":        "ATL",
    "Baltimore Orioles":     "BAL",
    "Boston Red Sox":        "BOS",
    "Chicago Cubs":          "CHC",
    "Chicago White Sox":     "CHW",
    "Cincinnati Reds":       "CIN",
    "Cleveland Guardians":   "CLE",
    "Colorado Rockies":      "COL",
    "Detroit Tigers":        "DET",
    "Houston Astros":        "HOU",
    "Kansas City Royals":    "KC",
    "Los Angeles Angels":    "LAA",
    "Los Angeles Dodgers":   "LAD",
    "Miami Marlins":         "MIA",
    "Milwaukee Brewers":     "MIL",
    "Minnesota Twins":       "MIN",
    "New York Mets":         "NYM",
    "New York Yankees":      "NYY",
    "Oakland Athletics":     "ATH",
    "Sacramento Athletics":  "ATH",
    "Athletics":             "ATH",
    "Philadelphia Phillies": "PHI",
    "Pittsburgh Pirates":    "PIT",
    "San Diego Padres":      "SD",
    "San Francisco Giants":  "SF",
    "Seattle Mariners":      "SEA",
    "St. Louis Cardinals":   "STL",
    "Tampa Bay Rays":        "TB",
    "Texas Rangers":         "TEX",
    "Toronto Blue Jays":     "TOR",
    "Washington Nationals":  "WSH",
}


def implied_prob(odds: float) -> float:
    if odds < 0:
        return abs(odds) / (abs(odds) + 100)
    return 100 / (odds + 100)


def score_to_prob(score: float) -> float:
    return 1.0 / (1.0 + math.exp(-score / SCORE_SCALE))


# ── 1. Validation status ──────────────────────────────────────────────────────
def check_validation_passes() -> bool:
    try:
        df = pd.read_csv(VALIDATION_CSV)
        df["roi_float"] = df["ROI"].str.rstrip("%").str.replace("+", "", regex=False).astype(float)
        from collections import defaultdict
        by_filter = defaultdict(list)
        for _, row in df.iterrows():
            by_filter[row["Filter"]].append(row["roi_float"])
        for flt, rois in by_filter.items():
            if len(rois) == 2 and all(r > 0 for r in rois):
                return True
    except Exception:
        pass
    return False


# ── 2. Team stats from mlb_features.csv ──────────────────────────────────────
def build_team_stats() -> dict:
    df = pd.read_csv(FEATURES_CSV)
    completed = df[
        df["home_moneyline"].notna()
        & df["away_moneyline"].notna()
        & df["home_score"].notna()
        & df["away_score"].notna()
    ].copy()

    stats = {}
    for team in sorted(set(completed["home_team"]) | set(completed["away_team"])):
        h = completed[completed["home_team"] == team]
        a = completed[completed["away_team"] == team]
        n = len(h) + len(a)
        if n == 0:
            continue
        wins  = int(h["home_win"].sum()) + int(a["away_win"].sum())
        rf    = h["home_score"].sum() + a["away_score"].sum()
        ra    = h["away_score"].sum() + a["home_score"].sum()
        stats[team] = {
            "win_pct":  wins / n,
            "run_diff": (rf - ra) / n,
            "games":    n,
        }
    return stats


# ── 3. Fetch today's scheduled games from latest scan ─────────────────────────
def fetch_live_games() -> pd.DataFrame:
    try:
        with sqlite3.connect(DB_FILE) as conn:
            scan_id_row = conn.execute(
                "SELECT scan_id FROM scans ORDER BY run_time DESC LIMIT 1"
            ).fetchone()
            if not scan_id_row:
                return pd.DataFrame()
            scan_id = scan_id_row[0]

            # Pivot h2h rows: one row per game with home_odds and away_odds
            query = """
                SELECT
                    event_id,
                    commence_time,
                    home_team,
                    away_team,
                    MAX(CASE WHEN outcome_name = home_team THEN odds END) AS home_odds,
                    MAX(CASE WHEN outcome_name = away_team THEN odds END) AS away_odds,
                    MAX(snapshot_time) AS snapshot_time
                FROM line_snapshots
                WHERE sport = 'baseball_mlb'
                  AND market = 'h2h'
                  AND scan_id = ?
                GROUP BY event_id, commence_time, home_team, away_team
                HAVING home_odds IS NOT NULL AND away_odds IS NOT NULL
                ORDER BY commence_time
            """
            df = pd.read_sql_query(query, conn, params=(scan_id,))
        return df
    except Exception as e:
        print(f"  [WARN] Could not fetch live games from DB: {e}")
        return pd.DataFrame()


# ── 4. Recommendation logic ───────────────────────────────────────────────────
def get_recommendation(edge: float, validation_passes: bool) -> str:
    prefix = "" if validation_passes else "PAPER ONLY | "

    if not validation_passes and edge < 0.15:
        return "PAPER ONLY - DO NOT BET"
    if edge >= 0.24:
        return f"{prefix}HIGH EDGE PAPER TRACK"
    if edge >= 0.20:
        return f"{prefix}STRONG WATCHLIST"
    if edge >= 0.15:
        return f"{prefix}WATCHLIST"
    return "DO NOT BET"


# ── 5. Apply edge formula to live games ──────────────────────────────────────
def build_live_picks(live_games: pd.DataFrame, team_stats: dict,
                     validation_passes: bool) -> pd.DataFrame:
    today_str = date.today().isoformat()
    rows = []
    for _, row in live_games.iterrows():
        full_home = row["home_team"]
        full_away = row["away_team"]
        abbr_home = MLB_TEAM_MAP.get(full_home, full_home)
        abbr_away = MLB_TEAM_MAP.get(full_away, full_away)

        h = team_stats.get(abbr_home, {"win_pct": 0.500, "run_diff": 0.0})
        a = team_stats.get(abbr_away, {"win_pct": 0.500, "run_diff": 0.0})

        raw_score = (
            (h["win_pct"] - a["win_pct"]) * 50
            + (h["run_diff"] - a["run_diff"]) * 10
            + HOME_FIELD_ADVANTAGE
        )

        model_home_prob = score_to_prob(raw_score)
        model_away_prob = 1.0 - model_home_prob

        home_ml = float(row["home_odds"])
        away_ml = float(row["away_odds"])
        h_imp   = implied_prob(home_ml)
        a_imp   = implied_prob(away_ml)
        total   = h_imp + a_imp
        mkt_h   = h_imp / total
        mkt_a   = a_imp / total

        home_edge = model_home_prob - mkt_h
        away_edge = model_away_prob - mkt_a

        if home_edge >= away_edge:
            pick, edge, mp, mkp, pml = abbr_home, home_edge, model_home_prob, mkt_h, home_ml
        else:
            pick, edge, mp, mkp, pml = abbr_away, away_edge, model_away_prob, mkt_a, away_ml

        sbook_fav  = abbr_home if home_ml < 0 else abbr_away
        mkt_agree  = pick == sbook_fav
        conf_score = round(min(abs(raw_score), 100), 2)

        game_time = row.get("commence_time", "")
        try:
            game_date = str(pd.to_datetime(game_time).date())
        except Exception:
            game_date = today_str

        rows.append({
            "Date":               game_date,
            "Game":               f"{full_away} @ {full_home}",
            "Game Time (UTC)":    game_time,
            "Pick":               pick,
            "Model Probability":  round(mp, 4),
            "Market Probability": round(mkp, 4),
            "Edge":               round(edge, 4),
            "Market Agreement":   mkt_agree,
            "Pick Odds":          pml,
            "Confidence Score":   conf_score,
            "Recommendation":     get_recommendation(edge, validation_passes),
            "Data Source":        "LIVE",
            "_event_id":          row["event_id"],
            "_home_team":         full_home,
            "_away_team":         full_away,
        })

    return pd.DataFrame(rows).sort_values("Edge", ascending=False).reset_index(drop=True)


# ── 6. Fallback: top picks from edge_analysis.csv ────────────────────────────
def build_fallback_picks(validation_passes: bool) -> pd.DataFrame:
    try:
        df = pd.read_csv(EDGE_ANALYSIS_CSV)
    except FileNotFoundError:
        print("  [WARN] edge_analysis.csv not found — no fallback data available.")
        return pd.DataFrame()

    top = df.sort_values("selected_edge", ascending=False).head(TOP_FALLBACK).copy()

    rows = []
    for _, r in top.iterrows():
        rows.append({
            "Date":               str(r["date"]),
            "Game":               r["matchup"],
            "Game Time (UTC)":    "",
            "Pick":               r["pick"],
            "Model Probability":  r["model_probability"],
            "Market Probability": r["market_probability"],
            "Edge":               r["selected_edge"],
            "Market Agreement":   r["market_agreement"],
            "Pick Odds":          r["pick_odds"],
            "Confidence Score":   r["confidence_score"],
            "Recommendation":     get_recommendation(r["selected_edge"], validation_passes),
            "Data Source":        "HISTORICAL",
        })

    return pd.DataFrame(rows)


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    today_str = date.today().isoformat()
    DAILY_REPORT_DIR.mkdir(exist_ok=True)
    apply_migrations(DB_FILE)  # additive/idempotent; makes this script safe to run standalone (--report-only)

    print(f"\n  Generating daily report  [{today_str}]")

    validation_passes = check_validation_passes()
    status = "PASS" if validation_passes else "FAIL — MODEL NOT APPROVED FOR LIVE BETTING"
    print(f"  Walk-forward validation: {status}")

    team_stats = build_team_stats()
    print(f"  Team stats loaded: {len(team_stats)} teams")

    live = fetch_live_games()
    if not live.empty:
        print(f"  Live games from DB: {len(live)}")
        picks = build_live_picks(live, team_stats, validation_passes)
        prediction_time = datetime.utcnow().isoformat() + "Z"
        ledger_written = 0
        ledger_skipped = 0
        for _, pick_row in picks.iterrows():
            selection = (
                pick_row["_home_team"]
                if pick_row["Pick"] == MLB_TEAM_MAP.get(pick_row["_home_team"], pick_row["_home_team"])
                else pick_row["_away_team"]
            )
            try:
                record_prediction(
                    DB_FILE,
                    Prediction(
                        league_id="MLB",
                        event_id=str(pick_row["_event_id"]),
                        market="h2h",
                        selection=str(selection),
                        model_probability=float(pick_row["Model Probability"]),
                        market_probability=float(pick_row["Market Probability"]),
                        edge_pct=float(pick_row["Edge"]) * 100,
                        offered_odds=int(pick_row["Pick Odds"]),
                        bookmaker="best-available",
                        model_name="mlb-edge-model",
                        model_version="frozen-v1",
                        feature_version="mlb_features_v1",
                        prediction_time=prediction_time,
                        commence_time=str(pick_row["Game Time (UTC)"]),
                        home_team=str(pick_row["_home_team"]),
                        away_team=str(pick_row["_away_team"]),
                        confidence_score=float(pick_row["Confidence Score"]),
                        recommendation=str(pick_row["Recommendation"]),
                        rationale=(
                            f"Model {float(pick_row['Model Probability']):.1%} vs market "
                            f"{float(pick_row['Market Probability']):.1%}; edge "
                            f"{float(pick_row['Edge']):.1%}."
                        ),
                        data_mode="live_paper",
                    ),
                )
                ledger_written += 1
            except Exception as exc:
                # A duplicate ledger record should not block the report itself.
                ledger_skipped += 1
                print(f"  Ledger skip: {pick_row['_event_id']} | {type(exc).__name__}")
        picks = picks.drop(columns=["_event_id", "_home_team", "_away_team"])
        print(f"  Picks generated: {len(picks)}")
        print(f"  Prediction ledger: {ledger_written} written, {ledger_skipped} skipped")
    else:
        print("  No live games found — no current report will be published.")
        picks = pd.DataFrame()

    if picks.empty:
        stale_report = Path(OUTPUT_CSV)
        if stale_report.exists():
            stale_report.unlink()
            print(f"  Removed stale report: {OUTPUT_CSV}")
        print("  No current picks available.")
        return

    # Save
    archive = DAILY_REPORT_DIR / f"daily_report_{today_str}.csv"
    picks.to_csv(archive, index=False)
    picks.to_csv(OUTPUT_CSV, index=False)

    print(f"  Saved: {OUTPUT_CSV}")
    print(f"  Archived: {archive}")
    print(f"\n  Report summary:")
    print(f"    Total picks:        {len(picks)}")

    high_edge = picks[picks["Edge"] >= 0.24]
    strong    = picks[(picks["Edge"] >= 0.20) & (picks["Edge"] < 0.24)]
    watchlist = picks[(picks["Edge"] >= 0.15) & (picks["Edge"] < 0.20)]
    disagree  = picks[picks["Market Agreement"] == False]

    print(f"    HIGH EDGE (24%+):   {len(high_edge)}")
    print(f"    STRONG (20-24%):    {len(strong)}")
    print(f"    WATCHLIST (15-20%): {len(watchlist)}")
    print(f"    Market disagree:    {len(disagree)}")
    print(f"\n  Top 5 picks by edge:")

    display_cols = ["Game", "Pick", "Edge", "Pick Odds", "Market Agreement", "Recommendation"]
    print(picks[display_cols].head(5).to_string(index=False))


if __name__ == "__main__":
    main()
