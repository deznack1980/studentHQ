"""Phase: NFL Model Diagnostics and Candidate Certification.

Investigates the 2021 walk-forward weak point, runs controlled feature-family
ablation, measures feature/coefficient stability across seasons, evaluates
calibration (including whether post-model calibration is justified using
development-only data), and certifies (or declines to certify) a candidate
for the eventual, separately-gated 2024 final-holdout evaluation.

Season 2024 is never loaded, queried, or evaluated anywhere in this script --
every data access goes through `load_development_matrix` (raises
HoldoutProtectionError on 2024) or `schedule_diagnostics` (raises the same
error if 2024 is ever passed in). No Odds API call, no production bet, no
NCAAF work, no ROI/betting metric anywhere in this file.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.model_training.dataset import (
    DEVELOPMENT_SEASONS,
    FINAL_HOLDOUT_SEASON,
    VALIDATION_SEASON,
    HoldoutProtectionError,
    load_development_matrix,
)
from sportsmodel.model_training.feature_families import FEATURE_FAMILIES, all_family_features
from sportsmodel.model_training.metrics import evaluate, expected_calibration_error
from sportsmodel.model_training.models import (
    RANDOM_SEED,
    SIMPLE_HEURISTIC_FEATURES,
    FeatureSubsetLogisticRegression,
    FullLogisticRegression,
)
from sportsmodel.model_training.walk_forward import (
    WALK_FORWARD_ORIGINS,
    _season_slice,
    aggregate_metrics,
    run_walk_forward,
)

DEFAULT_DB = "data/normalized/football.db"
OUT_DIR = Path("data") / "experiments"
REPORT_PATH = OUT_DIR / "nfl_diagnostics_report.json"
DIAGNOSTICS_LOG_PATH = OUT_DIR / "nfl_diagnostics_ablation_log.jsonl"


# ---------------------------------------------------------------------------
# Priority 2 / 4: season-by-season and feature-stability diagnostics
# ---------------------------------------------------------------------------

def schedule_diagnostics(db_file: str, league: str, seasons: tuple[int, ...]) -> dict:
    """Regular-season game counts and distinct-team counts per season --
    read directly from `games`, restricted to development seasons only."""
    if FINAL_HOLDOUT_SEASON in seasons:
        raise HoldoutProtectionError("schedule_diagnostics must never be called with the final holdout season")
    placeholders = ",".join("?" for _ in seasons)
    with closing(sqlite3.connect(db_file)) as conn:
        games_per_season = dict(conn.execute(
            f"SELECT season, COUNT(*) FROM games WHERE league_id = ? AND season_type = 'REG' "
            f"AND season IN ({placeholders}) GROUP BY season",
            (league, *seasons),
        ).fetchall())
        teams_per_season = dict(conn.execute(
            f"""
            SELECT season, COUNT(DISTINCT team_id) FROM (
                SELECT season, home_team_id AS team_id FROM games
                WHERE league_id = ? AND season_type = 'REG' AND season IN ({placeholders})
                UNION ALL
                SELECT season, away_team_id AS team_id FROM games
                WHERE league_id = ? AND season_type = 'REG' AND season IN ({placeholders})
            ) GROUP BY season
            """,
            (league, *seasons, league, *seasons),
        ).fetchall())
    return {
        "games_per_season": {int(k): int(v) for k, v in games_per_season.items()},
        "distinct_teams_per_season": {int(k): int(v) for k, v in teams_per_season.items()},
    }


def season_feature_diagnostics(fm) -> dict:
    """Priority 2/4: per development season, target base rate and per-feature
    missingness/mean/std/extreme-value counts (never touches 2024 -- fm is
    always produced by load_development_matrix)."""
    out = {}
    for season in sorted(fm.meta["season"].unique()):
        game_ids = fm.meta.index[fm.meta["season"] == season]
        y = fm.y.loc[fm.y.index.intersection(game_ids)]
        X = fm.X.loc[game_ids]
        feature_stats = {}
        for col in fm.X.columns:
            values = X[col]
            missing_rate = float(values.isna().mean())
            present = values.dropna()
            if len(present) > 1:
                mean = float(present.mean())
                std = float(present.std())
                extreme = int((np.abs(present - mean) > 4 * std).sum()) if std > 0 else 0
            elif len(present) == 1:
                mean, std, extreme = float(present.iloc[0]), 0.0, 0
            else:
                mean = std = None
                extreme = 0
            feature_stats[col] = {
                "missing_rate": round(missing_rate, 4),
                "mean": round(mean, 4) if mean is not None else None,
                "std": round(std, 4) if std is not None else None,
                "extreme_count_gt4sigma": extreme,
            }
        out[int(season)] = {
            "n_games": int(len(y)),
            "home_win_rate": round(float(y.mean()), 4) if len(y) else None,
            "feature_stats": feature_stats,
        }
    return out


# ---------------------------------------------------------------------------
# Priority 3: controlled feature-family ablation
# ---------------------------------------------------------------------------

def ablation_configs() -> dict[str, list[str]]:
    full_features = list(all_family_features())
    configs = {
        "core_baseline_4feat": list(SIMPLE_HEURISTIC_FEATURES),
        "full_30feat": full_features,
    }
    for family, feats in FEATURE_FAMILIES.items():
        configs[f"{family}_only"] = list(feats)
        configs[f"full_minus_{family}"] = [f for f in full_features if f not in feats]
    return configs


def run_ablation(fm) -> dict:
    summary = {}
    for cfg_name, feats in ablation_configs().items():
        model_factory = lambda feats=feats, cfg_name=cfg_name: FeatureSubsetLogisticRegression(
            features=tuple(feats), name=cfg_name,
        )
        results = run_walk_forward(model_factory, fm)
        per_origin = {r.eval_season: r.metrics.to_dict() for r in results}
        summary[cfg_name] = {
            "n_features": len(feats),
            "aggregate": aggregate_metrics(results),
            "per_origin_log_loss": {season: m["log_loss"] for season, m in per_origin.items()},
            "per_origin_brier": {season: m["brier_score"] for season, m in per_origin.items()},
            "validation_2023": per_origin.get(VALIDATION_SEASON),
        }
    return summary


def log_ablation_experiments(fm, league: str) -> None:
    """Writes one JSONL record per ablation config x origin, mirroring
    ExperimentRecord's shape but kept in a separate file from the original
    5-model walk-forward log so the two phases stay distinguishable."""
    from sportsmodel.experiment_log import build_record

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with DIAGNOSTICS_LOG_PATH.open("w", encoding="utf-8") as fh:
        for cfg_name, feats in ablation_configs().items():
            model_factory = lambda feats=feats, cfg_name=cfg_name: FeatureSubsetLogisticRegression(
                features=tuple(feats), name=cfg_name,
            )
            results = run_walk_forward(model_factory, fm)
            for r in results:
                record = build_record(
                    league=league, dataset_manifest_id=fm.manifest_id, dataset_manifest_path=fm.manifest_path,
                    feature_set_version=fm.feature_set_version, model_name=f"ablation_{cfg_name}",
                    model_config={"C": 1.0, "features": feats}, train_seasons=list(r.train_seasons),
                    eval_season=r.eval_season, random_seed=RANDOM_SEED, metrics=r.metrics.to_dict(),
                )
                fh.write(json.dumps(record.to_dict(), sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# Priority 4: year-to-year coefficient stability (standardized logistic
# regression fit independently on each single season, not an expanding
# window -- this isolates whether a feature's relationship with the outcome
# is stable across seasons, not just whether cumulative training helps).
# ---------------------------------------------------------------------------

def per_season_standardized_coefficients(fm, feature_names: tuple[str, ...], seasons: tuple[int, ...]) -> dict:
    coefs = {}
    for season in seasons:
        X, y = _season_slice(fm, season)
        if y.nunique() < 2:
            continue
        Xs = X[list(feature_names)]
        imputed = SimpleImputer(strategy="median").fit_transform(Xs)
        standardized = StandardScaler().fit_transform(imputed)
        model = LogisticRegression(C=1.0, max_iter=2000, random_state=RANDOM_SEED)
        model.fit(standardized, y)
        coefs[int(season)] = dict(zip(feature_names, (float(c) for c in model.coef_[0])))
    return coefs


def coefficient_stability_summary(coefs_by_season: dict[int, dict[str, float]], feature_names: tuple[str, ...]) -> dict:
    seasons = sorted(coefs_by_season)
    if len(seasons) < 2:
        return {"seasons": seasons, "pairwise_correlation": {}, "mean_pairwise_correlation": None, "sign_flip_features": []}
    matrix = np.array([[coefs_by_season[s][f] for f in feature_names] for s in seasons])
    corr = np.corrcoef(matrix)
    pairwise = {
        f"{seasons[i]}-{seasons[j]}": round(float(corr[i, j]), 4)
        for i in range(len(seasons)) for j in range(len(seasons)) if j > i
    }
    sign_flip_features = []
    for f_idx, feature in enumerate(feature_names):
        signs = set(np.sign(matrix[:, f_idx]).tolist()) - {0.0}
        if len(signs) > 1:
            sign_flip_features.append(feature)
    off_diag = corr[np.triu_indices_from(corr, k=1)]
    return {
        "seasons": seasons,
        "pairwise_correlation": pairwise,
        "mean_pairwise_correlation": round(float(np.mean(off_diag)), 4),
        "sign_flip_features": sign_flip_features,
    }


# ---------------------------------------------------------------------------
# Priority 5: calibration diagnostics, including a dev-only-trained
# comparison of raw vs. post-model calibration (isotonic / Platt). The
# calibrators are trained only on pooled out-of-fold predictions from
# origins strictly before the validation season -- 2024 is never involved.
# ---------------------------------------------------------------------------

def _fit_predict_per_origin(fm, model_factory, origins=WALK_FORWARD_ORIGINS) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    out = {}
    for train_seasons, eval_season in origins:
        X_train, y_train = _season_slice(fm, train_seasons)
        X_eval, y_eval = _season_slice(fm, eval_season)
        model = model_factory()
        model.fit(X_train, y_train)
        y_prob = model.predict_proba(X_eval)
        out[eval_season] = (y_eval.to_numpy(dtype=float), np.asarray(y_prob, dtype=float))
    return out


def calibration_method_comparison(fm) -> dict:
    preds = _fit_predict_per_origin(fm, lambda: FullLogisticRegression())
    dev_seasons = sorted(s for s in preds if s < VALIDATION_SEASON)
    pooled_y = np.concatenate([preds[s][0] for s in dev_seasons])
    pooled_p = np.concatenate([preds[s][1] for s in dev_seasons])
    val_y, val_p = preds[VALIDATION_SEASON]

    def _with_ece(metrics_obj) -> dict:
        d = metrics_obj.to_dict()
        d["ece"] = round(expected_calibration_error(metrics_obj.calibration_table), 4)
        return d

    raw = evaluate(val_y, val_p)

    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(pooled_p, pooled_y)
    iso_metrics = evaluate(val_y, iso.predict(val_p))

    platt = LogisticRegression()
    platt.fit(pooled_p.reshape(-1, 1), pooled_y)
    platt_metrics = evaluate(val_y, platt.predict_proba(val_p.reshape(-1, 1))[:, 1])

    return {
        "calibration_training_pool_seasons": dev_seasons,
        "calibration_training_pool_n": int(len(pooled_y)),
        "raw": _with_ece(raw),
        "isotonic_dev_calibrated": _with_ece(iso_metrics),
        "platt_dev_calibrated": _with_ece(platt_metrics),
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def run(league: str = "NFL", db_file: str = DEFAULT_DB) -> dict:
    fm = load_development_matrix(db_file, league=league)  # 2024 unreachable here -- see HoldoutProtectionError
    logging.info("%s development matrix: %s games, %s features, manifest=%s", league, len(fm.X), len(fm.feature_names), fm.manifest_id)

    report = {
        "league": league,
        "manifest_id": fm.manifest_id,
        "development_seasons": list(DEVELOPMENT_SEASONS),
        "validation_season": VALIDATION_SEASON,
        "schedule_diagnostics": schedule_diagnostics(db_file, league, DEVELOPMENT_SEASONS),
        "season_feature_diagnostics": season_feature_diagnostics(fm),
        "ablation": run_ablation(fm),
        "coefficient_stability": coefficient_stability_summary(
            per_season_standardized_coefficients(fm, fm.feature_names, DEVELOPMENT_SEASONS), fm.feature_names,
        ),
        "calibration_method_comparison": calibration_method_comparison(fm),
    }

    log_ablation_experiments(fm, league)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with REPORT_PATH.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)

    logging.info("Diagnostics report written to %s", REPORT_PATH)
    logging.info("Ablation experiment log written to %s", DIAGNOSTICS_LOG_PATH)
    logging.info("Season %s (final holdout) was never loaded or evaluated in this run.", FINAL_HOLDOUT_SEASON)
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    run()


if __name__ == "__main__":
    main()
