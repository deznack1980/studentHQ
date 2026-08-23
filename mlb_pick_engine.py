import sys
import math
import hashlib
from datetime import datetime, timezone

import pandas as pd

from config import load_config
from database import init_db
from sportsmodel.prediction_ledger import Prediction, record_prediction

INPUT = "mlb_features.csv"
OUTPUT = "mlb_picks.csv"
MODEL_NAME = "mlb_team_strength"
MODEL_VERSION = "1.0.0"
FEATURE_VERSION = "mlb_features_v1"

HOME_FIELD_ADVANTAGE = 3.0
SCORE_SCALE = 15.0


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def implied_prob(odds: float) -> float:
    """American odds -> raw implied probability (includes vig)."""
    if odds < 0:
        return abs(odds) / (abs(odds) + 100)
    return 100 / (odds + 100)


def score_to_prob(score: float) -> float:
    """Raw model score -> win probability via logistic sigmoid."""
    return 1.0 / (1.0 + math.exp(-score / SCORE_SCALE))


def build_event_id(game_key: str) -> str:
    return hashlib.sha256(f"MLB::{game_key}".encode("utf-8")).hexdigest()[:32]


def recommendation_for_edge(edge: float) -> str:
    if edge >= 0.05:
        return "BET"
    if edge >= 0.025:
        return "WATCH"
    return "TRACK"


def main() -> None:
    # ── Load & deduplicate ──────────────────────────────────────────────────
    df = pd.read_csv(INPUT)

    completed = df[
        df["home_moneyline"].notna()
        & df["away_moneyline"].notna()
        & df["home_score"].notna()
        & df["away_score"].notna()
    ].copy()

    completed["_date_only"] = pd.to_datetime(completed["date"]).dt.date.astype(str)
    completed["game_key"] = (
        completed["_date_only"] + "_" + completed["away_team"] + "@" + completed["home_team"]
    )

    sort_col = "game_id" if "game_id" in completed.columns else "date"
    completed = (
        completed
        .sort_values(sort_col, ascending=False)
        .drop_duplicates(subset="game_key", keep="first")
    )

    # ── Season team stats (independent of market) ───────────────────────────
    team_stats = {}
    for team in sorted(set(completed["home_team"]) | set(completed["away_team"])):
        home = completed[completed["home_team"] == team]
        away = completed[completed["away_team"] == team]
        wins = home["home_win"].sum() + away["away_win"].sum()
        games = len(home) + len(away)
        rf = home["home_score"].sum() + away["away_score"].sum()
        ra = home["away_score"].sum() + away["home_score"].sum()
        team_stats[team] = {
            "win_pct": wins / games if games else 0,
            "run_diff": (rf - ra) / games if games else 0,
        }

    # ── Pick generation ──────────────────────────────────────────────────────
    picks = []

    for _, row in completed.iterrows():
        home = row["home_team"]
        away = row["away_team"]
        h = team_stats[home]
        a = team_stats[away]

        raw_score = (
            (h["win_pct"] - a["win_pct"]) * 50
            + (h["run_diff"] - a["run_diff"]) * 10
            + HOME_FIELD_ADVANTAGE
        )

        model_home_prob = score_to_prob(raw_score)
        model_away_prob = 1.0 - model_home_prob

        home_ml = float(row["home_moneyline"])
        away_ml = float(row["away_moneyline"])
        home_raw_imp = implied_prob(home_ml)
        away_raw_imp = implied_prob(away_ml)

        total_imp = home_raw_imp + away_raw_imp
        market_home_prob = home_raw_imp / total_imp
        market_away_prob = away_raw_imp / total_imp

        home_edge = model_home_prob - market_home_prob
        away_edge = model_away_prob - market_away_prob

        if home_edge >= away_edge:
            pick = home
            selected_edge = home_edge
            model_prob = model_home_prob
            market_prob = market_home_prob
            pick_ml = home_ml
        else:
            pick = away
            selected_edge = away_edge
            model_prob = model_away_prob
            market_prob = market_away_prob
            pick_ml = away_ml

        sportsbook_fav = home if home_ml < 0 else away
        market_agreement = pick == sportsbook_fav
        confidence_score = round(min(abs(raw_score), 100), 2)
        recommendation = recommendation_for_edge(selected_edge)

        picks.append({
            "game_key": row["game_key"],
            "date": row["date"],
            "matchup": f"{away} @ {home}",
            "home_team": home,
            "away_team": away,
            "pick": pick,
            "confidence_score": confidence_score,
            "model_home_probability": round(model_home_prob, 4),
            "model_away_probability": round(model_away_prob, 4),
            "market_home_probability": round(market_home_prob, 4),
            "market_away_probability": round(market_away_prob, 4),
            "home_edge": round(home_edge, 4),
            "away_edge": round(away_edge, 4),
            "selected_edge": round(selected_edge, 4),
            "model_probability": round(model_prob, 4),
            "market_probability": round(market_prob, 4),
            "pick_odds": pick_ml,
            "sportsbook_favorite": sportsbook_fav,
            "market_agreement": market_agreement,
            "recommendation": recommendation,
            "home_moneyline": home_ml,
            "away_moneyline": away_ml,
            "home_win_pct": round(h["win_pct"], 3),
            "away_win_pct": round(a["win_pct"], 3),
            "home_run_diff": round(h["run_diff"], 2),
            "away_run_diff": round(a["run_diff"], 2),
            "raw_score": round(raw_score, 3),
        })

    out = pd.DataFrame(picks)
    out = out.sort_values("selected_edge", ascending=False).reset_index(drop=True)

    dupes = out[out.duplicated(subset="game_key", keep=False)]
    if not dupes.empty:
        print(
            f"ERROR: duplicate game_key ({len(dupes)} rows):\n"
            + dupes[["game_key", "matchup", "pick"]].to_string(index=False),
            file=sys.stderr,
        )
        sys.exit(1)

    out.to_csv(OUTPUT, index=False)

    # ── Immutable prediction ledger ──────────────────────────────────────────
    cfg = load_config()
    init_db(cfg.db_file)
    prediction_time = utc_now_iso()
    ledger_written = 0
    ledger_skipped = 0

    for _, row in out.iterrows():
        try:
            record_prediction(
                cfg.db_file,
                Prediction(
                    league_id="MLB",
                    event_id=build_event_id(str(row["game_key"])),
                    market="h2h",
                    selection=str(row["pick"]),
                    model_probability=float(row["model_probability"]),
                    market_probability=float(row["market_probability"]),
                    edge_pct=float(row["selected_edge"]) * 100.0,
                    offered_odds=int(float(row["pick_odds"])),
                    bookmaker="market_input",
                    model_name=MODEL_NAME,
                    model_version=MODEL_VERSION,
                    feature_version=FEATURE_VERSION,
                    prediction_time=prediction_time,
                    commence_time=str(row["date"]),
                    home_team=str(row["home_team"]),
                    away_team=str(row["away_team"]),
                    confidence_score=float(row["confidence_score"]),
                    recommendation=str(row["recommendation"]),
                    stake_units=1.0 if row["recommendation"] == "BET" else 0.0,
                    rationale=(
                        f"Model {float(row['model_probability']):.1%} vs market "
                        f"{float(row['market_probability']):.1%}; edge "
                        f"{float(row['selected_edge']):.1%}."
                    ),
                ),
            )
            ledger_written += 1
        except Exception as exc:
            # A duplicate ledger record should not block the model output file.
            ledger_skipped += 1
            print(f"Ledger skip: {row['game_key']} | {type(exc).__name__}", file=sys.stderr)

    agrees = int(out["market_agreement"].sum())
    disagrees = len(out) - agrees
    print(f"Picks created    : {len(out)}")
    print(f"Market agrees    : {agrees}  ({agrees/len(out):.1%})")
    print(f"Market disagrees : {disagrees}  ({disagrees/len(out):.1%})")
    print(f"Edge range       : {out['selected_edge'].min():.4f} to {out['selected_edge'].max():.4f}")
    print(f"Avg edge         : {out['selected_edge'].mean():.4f}  ({out['selected_edge'].mean()*100:.2f}%)")
    print(f"Ledger written   : {ledger_written}")
    print(f"Ledger skipped   : {ledger_skipped}")
    print(f"Saved: {OUTPUT}")
    print()
    pd.set_option("display.width", 140)
    pd.set_option("display.float_format", "{:.4f}".format)
    print(out[["matchup", "pick", "model_probability", "market_probability",
               "selected_edge", "pick_odds", "recommendation", "market_agreement"]].head(10).to_string(index=False))


if __name__ == "__main__":
    main()
