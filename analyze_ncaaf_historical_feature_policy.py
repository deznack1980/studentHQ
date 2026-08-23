"""NCAAF FBS-modeling-scope phase, Task 6: test (not assume) whether
historical rolling team-form statistics for the FBS-vs-FBS predictive model
should be computed from:

  Policy A: only a team's prior FBS-vs-FBS games this season, or
  Policy B: all of a team's prior games this season, including any against
            FCS/lower-division opponents (this is what the existing,
            already-generated `feature_store` rolling features reflect --
            they were computed before any FBS-scoping policy existed).

Both policies are point-in-time safe (a game played before kickoff is
legitimately "information available before kickoff" regardless of the
opponent's division) -- the real question this script tests is whether
mixing in FCS-opponent games measurably helps or distorts the FBS-vs-FBS
predictive signal, not whether it leaks information.

This is a standalone, read-only analysis against `games` (never
`feature_store`, never any canonical schema) -- it does not modify, extend,
or regenerate any canonical historical feature data. Season 2024 is never
loaded or evaluated.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.model_training.dataset import DEVELOPMENT_SEASONS, REGULAR_SEASON_TYPE, VALIDATION_SEASON
from sportsmodel.model_training.metrics import evaluate
from sportsmodel.model_training.models import RANDOM_SEED
from sportsmodel.model_training.ncaaf_population import DEFAULT_CLASSIFICATION_PATH, load_classification

DB_FILE = "data/normalized/football.db"
LEAGUE = "NCAAF"
WINDOW = 5
OUT_PATH = Path("data") / "experiments" / "ncaaf_historical_feature_policy_report.json"


def _load_games(db_file: str, seasons: tuple[int, ...]) -> pd.DataFrame:
    placeholders = ",".join("?" for _ in seasons)
    with closing(sqlite3.connect(db_file)) as conn:
        games = pd.read_sql_query(
            f"""
            SELECT game_id, season, commence_time, home_team_id, away_team_id, home_score, away_score
            FROM games
            WHERE league_id = ? AND season IN ({placeholders}) AND season_type = ?
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY season, commence_time
            """,
            conn, params=(LEAGUE, *seasons, REGULAR_SEASON_TYPE[LEAGUE]),
        )
    return games


def _team_season_game_log(games: pd.DataFrame, classification) -> dict[tuple[str, int], list[dict]]:
    """team_id, season -> chronologically-ordered list of that team's own
    games this season, each annotated with the opponent's division for that
    same season (so Policy A can filter on it)."""
    log: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for row in games.itertuples():
        season = int(row.season)
        for team_id, opp_id, own_score, opp_score in (
            (row.home_team_id, row.away_team_id, row.home_score, row.away_score),
            (row.away_team_id, row.home_team_id, row.away_score, row.home_score),
        ):
            opp_div = classification.division_of(season, opp_id)
            win = 1.0 if own_score > opp_score else (0.0 if own_score < opp_score else 0.5)
            log[(team_id, season)].append({
                "game_id": row.game_id, "commence_time": row.commence_time,
                "opponent_id": opp_id, "opponent_division": opp_div,
                "own_score": own_score, "opp_score": opp_score, "win": win,
            })
    for key in log:
        log[key].sort(key=lambda g: g["commence_time"])
    return log


def _rolling_stat(prior_games: list[dict], window: int = WINDOW) -> tuple[float, float]:
    """Mirrors the production semantics: requires >= `window` qualifying
    prior games, else both stats are NaN; uses exactly the most recent
    `window` of them."""
    if len(prior_games) < window:
        return float("nan"), float("nan")
    recent = prior_games[-window:]
    win_rate = sum(g["win"] for g in recent) / window
    point_diff = sum(g["own_score"] - g["opp_score"] for g in recent) / window
    return win_rate, point_diff


def compute_policy_features(games: pd.DataFrame, classification) -> pd.DataFrame:
    """One row per (eligible-target-game side), with both policies' rolling
    stats computed at that game's own point in time."""
    game_log = _team_season_game_log(games, classification)
    per_team_game: dict[tuple[str, str], dict] = {}  # (game_id, team_id) -> stats

    for (team_id, season), entries in game_log.items():
        for i, entry in enumerate(entries):
            prior_all = entries[:i]  # Policy B: all prior games this season
            prior_fbs_only = [g for g in prior_all if g["opponent_division"] == "fbs"]  # Policy A

            b_wr, b_pd = _rolling_stat(prior_all)
            a_wr, a_pd = _rolling_stat(prior_fbs_only)
            per_team_game[(entry["game_id"], team_id)] = {
                "season": season, "policy_a_win_rate": a_wr, "policy_a_point_diff": a_pd,
                "policy_b_win_rate": b_wr, "policy_b_point_diff": b_pd,
                "n_prior_all": len(prior_all), "n_prior_fbs_only": len(prior_fbs_only),
            }
    return per_team_game


def build_diffed_matrix(games: pd.DataFrame, classification, per_team_game: dict) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """FBS-vs-FBS eligible target games only. Returns (X, y, season) with
    columns policy_a_win_rate/point_diff and policy_b_win_rate/point_diff,
    each home-minus-away."""
    rows = []
    seasons_out = []
    y = []
    game_ids = []
    for row in games.itertuples():
        season = int(row.season)
        home_div = classification.division_of(season, row.home_team_id)
        away_div = classification.division_of(season, row.away_team_id)
        if home_div != "fbs" or away_div != "fbs":
            continue
        if row.home_score == row.away_score:
            continue
        home = per_team_game[(row.game_id, row.home_team_id)]
        away = per_team_game[(row.game_id, row.away_team_id)]
        rows.append({
            "policy_a_win_rate": home["policy_a_win_rate"] - away["policy_a_win_rate"],
            "policy_a_point_diff": home["policy_a_point_diff"] - away["policy_a_point_diff"],
            "policy_b_win_rate": home["policy_b_win_rate"] - away["policy_b_win_rate"],
            "policy_b_point_diff": home["policy_b_point_diff"] - away["policy_b_point_diff"],
        })
        seasons_out.append(season)
        y.append(1 if row.home_score > row.away_score else 0)
        game_ids.append(row.game_id)
    X = pd.DataFrame(rows, index=game_ids)
    return X, pd.Series(y, index=game_ids), pd.Series(seasons_out, index=game_ids)


def _walk_forward_log_loss(X: pd.DataFrame, y: pd.Series, seasons: pd.Series, feature_cols: list[str]) -> dict[int, float]:
    results = {}
    for eval_season in range(2019, VALIDATION_SEASON + 1):
        train_mask = seasons < eval_season
        eval_mask = seasons == eval_season
        if train_mask.sum() == 0 or eval_mask.sum() == 0:
            continue
        X_train, y_train = X.loc[train_mask, feature_cols], y.loc[train_mask]
        X_eval, y_eval = X.loc[eval_mask, feature_cols], y.loc[eval_mask]

        imputer = SimpleImputer(strategy="median", keep_empty_features=True)
        X_train_imp = imputer.fit_transform(X_train)
        X_eval_imp = imputer.transform(X_eval)

        model = LogisticRegression(C=1.0, max_iter=2000, random_state=RANDOM_SEED)
        model.fit(X_train_imp, y_train)
        y_prob = model.predict_proba(X_eval_imp)[:, 1]
        results[eval_season] = evaluate(y_eval, y_prob).log_loss
    return results


def run() -> dict:
    classification = load_classification(DEFAULT_CLASSIFICATION_PATH)
    games = _load_games(DB_FILE, DEVELOPMENT_SEASONS)  # 2016-2023 only -- 2024 never loaded

    per_team_game = compute_policy_features(games, classification)
    X, y, seasons = build_diffed_matrix(games, classification, per_team_game)

    policy_a_ll = _walk_forward_log_loss(X, y, seasons, ["policy_a_win_rate", "policy_a_point_diff"])
    policy_b_ll = _walk_forward_log_loss(X, y, seasons, ["policy_b_win_rate", "policy_b_point_diff"])

    # Descriptive: how often does an FBS team's prior-game history this
    # season actually include a non-FBS opponent at all?
    fbs_team_seasons = [
        (team_id, season) for (team_id, season) in {(tid, s) for (_, tid), stats in per_team_game.items() for s in [stats["season"]]}
    ]
    exposure = []
    for (game_id, team_id), stats in per_team_game.items():
        if stats["n_prior_all"] > 0:
            exposure.append(1.0 if stats["n_prior_all"] != stats["n_prior_fbs_only"] else 0.0)
    fraction_with_any_non_fbs_history = float(np.mean(exposure)) if exposure else None

    report = {
        "window": WINDOW,
        "eligible_fbs_vs_fbs_games": int(len(X)),
        "policy_a_log_loss_by_origin": policy_a_ll,
        "policy_b_log_loss_by_origin": policy_b_ll,
        "policy_a_mean_log_loss": round(float(np.mean(list(policy_a_ll.values()))), 4) if policy_a_ll else None,
        "policy_b_mean_log_loss": round(float(np.mean(list(policy_b_ll.values()))), 4) if policy_b_ll else None,
        "fraction_of_team_game_rows_with_any_non_fbs_prior_opponent": round(fraction_with_any_non_fbs_history, 4) if fraction_with_any_non_fbs_history is not None else None,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    report = run()
    logging.info(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
