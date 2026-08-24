"""Phase: NCAAF FBS Model Diagnostics and Candidate Certification.

Runs on the canonical FBS-vs-FBS-only NCAAF development population
established by the population-correction phase
(`SportsModel/model_training/ncaaf_population.py`,
`data/manifests/ncaaf_team_division_by_season.json`). Covers Priorities
3 (feature-family ablation), 4 (PBP/efficiency-gap analysis), 5
(season-by-season stability), and 6 (calibration diagnostics) of the NCAAF
diagnostics phase. Priority 7 (model-family comparison) reuses the
already-run `data/experiments/ncaaf_fbs_walk_forward_log.jsonl`.

Season 2024 is never loaded, queried, or evaluated -- every data access
goes through `load_development_matrix` (raises `HoldoutProtectionError` on
2024) followed by `filter_to_fbs_universe` (never touches 2024 either). No
Odds API call, no ODDS_API_KEY requirement, no bet, no ROI.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.data_pipeline.features import applicable_features
from sportsmodel.model_training.dataset import DEVELOPMENT_SEASONS, FINAL_HOLDOUT_SEASON, VALIDATION_SEASON, load_development_matrix
from sportsmodel.model_training.feature_families import FEATURE_FAMILIES
from sportsmodel.model_training.metrics import evaluate, expected_calibration_error
from sportsmodel.model_training.models import RANDOM_SEED, SIMPLE_HEURISTIC_FEATURES, FeatureSubsetLogisticRegression, FullLogisticRegression
from sportsmodel.model_training.ncaaf_population import DEFAULT_CLASSIFICATION_PATH, filter_to_fbs_universe, load_classification
from sportsmodel.model_training.walk_forward import WALK_FORWARD_ORIGINS, _season_slice, aggregate_metrics, run_walk_forward

DEFAULT_DB = "data/normalized/football.db"
LEAGUE = "NCAAF"
OUT_DIR = Path("data") / "experiments"
REPORT_PATH = OUT_DIR / "ncaaf_diagnostics_report.json"
DIAGNOSTICS_LOG_PATH = OUT_DIR / "ncaaf_diagnostics_ablation_log.jsonl"

PBP_PRESENT_SEASONS = (2016, 2017, 2018, 2019, 2020, 2021)
PBP_ABSENT_SEASONS = (2022, 2023)


def load_fbs_matrix(db_file: str = DEFAULT_DB):
    fm = load_development_matrix(db_file, league=LEAGUE)  # 2024 unreachable here
    classification = load_classification(DEFAULT_CLASSIFICATION_PATH)
    fbs_fm, exclusion_report = filter_to_fbs_universe(fm, db_file, classification)
    return fbs_fm, classification, exclusion_report


# ---------------------------------------------------------------------------
# Priority 5: season-by-season stability diagnostics
# ---------------------------------------------------------------------------

def season_feature_diagnostics(fm) -> dict:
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
# Priority 3: controlled feature-family ablation (NCAAF has no personnel
# features at all -- applicable_features("NCAAF") already excludes them, so
# "personnel_only" is skipped and "full_minus_personnel" is a documented
# no-op, not silently omitted).
# ---------------------------------------------------------------------------

def ncaaf_feature_families() -> dict[str, tuple[str, ...]]:
    applicable = {fd.feature_name for fd in applicable_features(LEAGUE)}
    return {family: tuple(f for f in feats if f in applicable) for family, feats in FEATURE_FAMILIES.items()}


def ablation_configs() -> dict[str, list[str]]:
    families = ncaaf_feature_families()
    full_features = sorted({fd.feature_name for fd in applicable_features(LEAGUE)})
    configs = {
        "core_baseline_4feat": list(SIMPLE_HEURISTIC_FEATURES),
        "full_applicable": full_features,
    }
    for family, feats in families.items():
        if not feats:
            continue  # personnel: 0 features for NCAAF, nothing to ablate
        configs[f"{family}_only"] = list(feats)
        configs[f"full_minus_{family}"] = [f for f in full_features if f not in feats]
    return configs


def run_ablation(fbs_fm) -> dict:
    summary = {}
    for cfg_name, feats in ablation_configs().items():
        model_factory = lambda feats=feats, cfg_name=cfg_name: FeatureSubsetLogisticRegression(features=tuple(feats), name=cfg_name)
        results = run_walk_forward(model_factory, fbs_fm)
        per_origin = {r.eval_season: r.metrics.to_dict() for r in results}
        summary[cfg_name] = {
            "n_features": len(feats),
            "aggregate": aggregate_metrics(results),
            "per_origin_log_loss": {season: m["log_loss"] for season, m in per_origin.items()},
            "validation_2023": per_origin.get(VALIDATION_SEASON),
        }
    return summary


def log_ablation_experiments(fbs_fm, classification) -> None:
    from sportsmodel.experiment_log import build_record

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with DIAGNOSTICS_LOG_PATH.open("w", encoding="utf-8") as fh:
        for cfg_name, feats in ablation_configs().items():
            model_factory = lambda feats=feats, cfg_name=cfg_name: FeatureSubsetLogisticRegression(features=tuple(feats), name=cfg_name)
            results = run_walk_forward(model_factory, fbs_fm)
            for r in results:
                record = build_record(
                    league=LEAGUE, dataset_manifest_id=fbs_fm.manifest_id, dataset_manifest_path=fbs_fm.manifest_path,
                    feature_set_version=fbs_fm.feature_set_version, model_name=f"ablation_{cfg_name}",
                    model_config={"C": 1.0, "features": feats}, train_seasons=list(r.train_seasons),
                    eval_season=r.eval_season, random_seed=RANDOM_SEED, metrics=r.metrics.to_dict(),
                )
                record_dict = record.to_dict()
                record_dict["population_scope"] = "fbs_vs_fbs_only"
                record_dict["classification_manifest_id"] = classification.manifest_id
                fh.write(json.dumps(record_dict, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# Priority 4: PBP/efficiency-gap analysis. Efficiency features are fully
# available 2016-2021 (PBP_PRESENT_SEASONS) and 100% missing 2022-2023
# (PBP_ABSENT_SEASONS). Compares full vs full-minus-efficiency (already
# covered by the ablation above) plus a targeted look at whether the
# PBP-present -> PBP-absent transition itself destabilizes anything.
# ---------------------------------------------------------------------------

def pbp_transition_diagnostics(fbs_fm) -> dict:
    coefs_by_origin = {}
    pred_stats_by_origin = {}
    efficiency_features = tuple(ncaaf_feature_families()["efficiency"])
    full_features = sorted({fd.feature_name for fd in applicable_features(LEAGUE)})

    for train_seasons, eval_season in WALK_FORWARD_ORIGINS:
        X_train, y_train = _season_slice(fbs_fm, train_seasons)
        X_eval, y_eval = _season_slice(fbs_fm, eval_season)
        if X_train.empty or X_eval.empty:
            continue
        model = FullLogisticRegression()
        model.fit(X_train, y_train)
        y_prob = model.predict_proba(X_eval)

        coef_map = dict(zip(full_features, model._model.coef_[0][: len(full_features)]))
        coefs_by_origin[eval_season] = {f: round(float(coef_map[f]), 4) for f in efficiency_features}
        pred_stats_by_origin[eval_season] = {
            "mean": round(float(np.mean(y_prob)), 4), "std": round(float(np.std(y_prob)), 4),
            "efficiency_missing_rate_in_eval": round(float(X_eval[list(efficiency_features)].isna().mean().mean()), 4),
        }

    return {
        "pbp_present_seasons": list(PBP_PRESENT_SEASONS),
        "pbp_absent_seasons": list(PBP_ABSENT_SEASONS),
        "efficiency_feature_coefficients_by_origin": coefs_by_origin,
        "prediction_stats_by_origin": pred_stats_by_origin,
        "note": (
            "Efficiency-feature coefficients and prediction-distribution stats are reported per origin so a "
            "reader can see directly whether the 2022/2023 (PBP-absent) origins show a coefficient sign flip or "
            "a prediction-distribution shift relative to 2019-2021 (PBP-present) -- see the report's narrative "
            "for the interpretation, since a raw JSON diff isn't self-explanatory."
        ),
    }


# ---------------------------------------------------------------------------
# Priority 5 (coefficient stability): standardized per-season logistic
# regression, same method as the NFL diagnostics phase.
# ---------------------------------------------------------------------------

def per_season_standardized_coefficients(fbs_fm, feature_names: tuple[str, ...], seasons: tuple[int, ...]) -> dict:
    coefs = {}
    for season in seasons:
        X, y = _season_slice(fbs_fm, season)
        if y.nunique() < 2 or len(y) < 10:
            continue
        Xs = X[list(feature_names)]
        # keep_empty_features=True: efficiency features are 100% missing in
        # the PBP-absent seasons (2022-2023) -- without this, SimpleImputer
        # silently drops the all-missing columns, shifting every downstream
        # column's position (the exact bug already fixed for the production
        # model's own imputer; see _ImputeWithIndicators in models.py).
        imputed = SimpleImputer(strategy="median", keep_empty_features=True).fit_transform(Xs)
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
# Priority 6: calibration diagnostics + dev-only calibration comparison.
# ---------------------------------------------------------------------------

def _fit_predict_per_origin(fbs_fm, model_factory, origins=WALK_FORWARD_ORIGINS) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    out = {}
    for train_seasons, eval_season in origins:
        X_train, y_train = _season_slice(fbs_fm, train_seasons)
        X_eval, y_eval = _season_slice(fbs_fm, eval_season)
        if X_train.empty or X_eval.empty:
            continue
        model = model_factory()
        model.fit(X_train, y_train)
        y_prob = model.predict_proba(X_eval)
        out[eval_season] = (y_eval.to_numpy(dtype=float), np.asarray(y_prob, dtype=float))
    return out


def calibration_method_comparison(fbs_fm) -> dict:
    preds = _fit_predict_per_origin(fbs_fm, lambda: FullLogisticRegression())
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

    per_origin_ece = {
        season: round(expected_calibration_error(evaluate(y, p).calibration_table), 4)
        for season, (y, p) in preds.items()
    }

    return {
        "calibration_training_pool_seasons": dev_seasons,
        "calibration_training_pool_n": int(len(pooled_y)),
        "raw": _with_ece(raw),
        "isotonic_dev_calibrated": _with_ece(iso_metrics),
        "platt_dev_calibrated": _with_ece(platt_metrics),
        "ece_by_origin_raw_model": per_origin_ece,
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def run() -> dict:
    fbs_fm, classification, exclusion_report = load_fbs_matrix()
    logging.info("%s FBS-vs-FBS development matrix: %s games, %s features", LEAGUE, len(fbs_fm.X), len(fbs_fm.feature_names))

    report = {
        "league": LEAGUE,
        "manifest_id": fbs_fm.manifest_id,
        "classification_manifest_id": classification.manifest_id,
        "development_seasons": list(DEVELOPMENT_SEASONS),
        "validation_season": VALIDATION_SEASON,
        "fbs_population_exclusion_report": exclusion_report,
        "season_feature_diagnostics": season_feature_diagnostics(fbs_fm),
        "ablation": run_ablation(fbs_fm),
        "pbp_transition_diagnostics": pbp_transition_diagnostics(fbs_fm),
        "coefficient_stability": coefficient_stability_summary(
            per_season_standardized_coefficients(fbs_fm, fbs_fm.feature_names, DEVELOPMENT_SEASONS), fbs_fm.feature_names,
        ),
        "calibration_method_comparison": calibration_method_comparison(fbs_fm),
    }

    log_ablation_experiments(fbs_fm, classification)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with REPORT_PATH.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)

    logging.info("Diagnostics report written to %s", REPORT_PATH)
    logging.info("Season %s (final holdout) was never loaded or evaluated in this run.", FINAL_HOLDOUT_SEASON)
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    run()


if __name__ == "__main__":
    main()
