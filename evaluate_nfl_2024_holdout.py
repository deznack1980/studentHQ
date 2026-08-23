"""Phase: NFL 2024 Final Holdout Evaluation -- ONE-TIME USE.

Authorized exactly once, against the already-certified candidate
(`data/manifests/nfl_candidate_certification_v1.json`): the frozen
`full_logistic_regression` (30 features, C=1.0, per-fold median imputation +
missingness indicators, no scaling, no post-model calibration), trained on
the full certified development window (2016-2023), evaluated on NFL season
2024 exactly once.

HARD RULES enforced structurally, not just by convention:

- `allow_holdout=True` appears exactly once in this entire file (see
  `run()`, the call that loads `seasons=(FINAL_HOLDOUT_SEASON,)`) -- the
  training call loads only `DEVELOPMENT_SEASONS` through the normal,
  holdout-protected path. A static test enforces this.
- `evaluate_candidate_on_holdout` (the function that actually fits and
  scores the model) never fits anything on the holdout matrix: it calls
  `model.fit(train_fm.X, train_fm.y)` once, then only
  `model.predict_proba(holdout_fm.X)`, which internally calls the already-
  fitted imputer's `.transform` (never `.fit`/`.fit_transform`) -- see
  `FullLogisticRegression`/`_ImputeWithIndicators` in
  `SportsModel/model_training/models.py`, unchanged since certification.
- No scaling step exists in this model (see the certification manifest).
- No calibration step is fit anywhere in this file.
- No threshold selection: probabilities are reported as-is; the 0.5 cutoff
  used to report accuracy "for context" is the same fixed convention
  `metrics.evaluate` already applies everywhere else in this codebase, not
  something chosen using 2024.
- No hyperparameter search of any kind.
- No Odds API import, no ROI/profit calculation, no bet generation.

Consumption guard: `run()` refuses to execute a second time as a "fresh"
evaluation once its consumed-marker file already exists -- see
`HoldoutAlreadyConsumedError` and `guard_not_already_consumed`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.model_training.dataset import (
    DEVELOPMENT_SEASONS,
    FINAL_HOLDOUT_SEASON,
    load_development_matrix,
    load_manifest,
    verify_manifest_integrity,
)
from sportsmodel.model_training.feature_families import all_family_features
from sportsmodel.model_training.metrics import evaluate, expected_calibration_error
from sportsmodel.model_training.models import FullLogisticRegression, NaiveBaseRate, RANDOM_SEED

DEFAULT_DB = "data/normalized/football.db"
CERTIFICATION_MANIFEST_PATH = Path("data") / "manifests" / "nfl_candidate_certification_v1.json"
CONSUMED_MARKER_PATH = Path("data") / "manifests" / "nfl_2024_holdout_consumed_v1.json"
ARTIFACT_PATH = Path("data") / "experiments" / "nfl_2024_holdout_evaluation.json"
PREDICTIONS_PATH = Path("data") / "experiments" / "nfl_2024_holdout_predictions.jsonl"


class HoldoutAlreadyConsumedError(Exception):
    """Raised when the one-time final-holdout evaluation is attempted a
    second time as if it were still untouched."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git_commit_sha() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def load_certified_candidate(path: Path = CERTIFICATION_MANIFEST_PATH) -> dict:
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def assert_no_drift(candidate: dict, db_file: str, manifest_dir: str | Path | None = None) -> None:
    """Priority 1.7: verify the certified candidate can be reproduced exactly
    before any holdout access is attempted. Raises AssertionError (stop, do
    not touch the holdout season) on any mismatch between what certification
    recorded and the live dataset/code state. Read-only: only counts rows
    and compares static lists -- never reads any season's outcomes."""
    kwargs = {} if manifest_dir is None else {"manifest_dir": manifest_dir}
    live_manifest = load_manifest(candidate["league"], **kwargs)
    verify_manifest_integrity(db_file, candidate["league"], live_manifest)

    if live_manifest["manifest_id"] != candidate["dataset_manifest_id"]:
        raise AssertionError(
            f"Dataset manifest drifted since certification: live={live_manifest['manifest_id']!r} "
            f"certified={candidate['dataset_manifest_id']!r}. Refusing to evaluate the holdout."
        )

    live_features = sorted(all_family_features())
    if live_features != candidate["feature_list"]:
        raise AssertionError("Feature list drifted since certification. Refusing to evaluate the holdout.")

    # FullLogisticRegression.config intentionally omits "penalty" (sklearn's
    # default, not passed explicitly -- see its docstring), so compare the
    # one hyperparameter that's actually configurable here rather than the
    # whole dict.
    default_model = FullLogisticRegression()
    if default_model.config["C"] != candidate["hyperparameters"]["C"]:
        raise AssertionError("Model C hyperparameter drifted since certification. Refusing to evaluate the holdout.")
    if RANDOM_SEED != candidate["random_seed"]:
        raise AssertionError("Random seed drifted since certification. Refusing to evaluate the holdout.")
    if candidate["model_class"] != "sportsmodel.model_training.models.FullLogisticRegression":
        raise AssertionError("Certified model class is not FullLogisticRegression. Refusing to evaluate the holdout.")


def guard_not_already_consumed(marker_path: Path = CONSUMED_MARKER_PATH) -> None:
    marker_path = Path(marker_path)
    if marker_path.exists():
        raise HoldoutAlreadyConsumedError(
            f"{marker_path} already exists -- this holdout season was already evaluated exactly once. "
            "Refusing to run again as a fresh evaluation; see the existing artifact instead."
        )


def _count_games_in_season(db_file: str, league: str, season: int) -> int:
    """Raw regular-season game count (including ties) for one season --
    descriptive only, used for the eligible/excluded accounting in the
    report. Reads schedule metadata, not any outcome used for fitting."""
    with closing(sqlite3.connect(db_file)) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM games WHERE league_id = ? AND season = ? AND season_type = 'REG'",
            (league, season),
        ).fetchone()[0]


def evaluate_candidate_on_holdout(
    *, train_fm, holdout_fm, candidate: dict, git_sha_before: str | None,
    raw_holdout_game_count: int, certified_candidate_manifest_sha256: str,
) -> tuple[dict, list[dict]]:
    """Pure (no file I/O, no path globals, no holdout-protection guard):
    fits `FullLogisticRegression` on `train_fm` only, scores it on
    `holdout_fm`, and returns (artifact_dict, prediction_records).
    Holdout-season-agnostic on purpose -- callers decide which season is
    authorized (`run`, below, is the only caller that uses the real final
    holdout season); this lets the evaluation math itself be exercised in
    tests against a fixture season with no relation to the real one."""
    model = FullLogisticRegression()
    model.fit(train_fm.X, train_fm.y)  # imputer statistics frozen here, from train_fm only
    y_prob = np.asarray(model.predict_proba(holdout_fm.X), dtype=float)  # transform only -- no fitting
    y_true = holdout_fm.y

    metrics = evaluate(y_true, y_prob)
    ece = expected_calibration_error(metrics.calibration_table)

    naive = NaiveBaseRate()
    naive.fit(train_fm.X, train_fm.y)
    naive_prob = naive.predict_proba(holdout_fm.X)
    naive_metrics = evaluate(y_true, naive_prob)
    naive_ece = expected_calibration_error(naive_metrics.calibration_table)

    eligible = len(y_true)
    excluded = raw_holdout_game_count - eligible
    holdout_season = int(holdout_fm.meta["season"].iloc[0]) if len(holdout_fm.meta) else None

    prediction_records = [
        {"game_id": str(gid), "y_true": int(y_true.loc[gid]), "y_prob": round(float(p), 6)}
        for gid, p in zip(holdout_fm.y.index, y_prob)
    ]

    artifact = {
        "phase": "NFL Final Holdout Evaluation",
        "status": "CONSUMED",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "league": candidate["league"],
        "holdout_season": holdout_season,
        "certified_candidate_manifest_path": candidate.get("_source_path"),
        "certified_candidate_manifest_sha256": certified_candidate_manifest_sha256,
        "certification_id": candidate["certification_id"],
        "dataset_manifest_id": train_fm.manifest_id,
        "dataset_manifest_path": train_fm.manifest_path,
        "dataset_feature_set_version": train_fm.feature_set_version,
        "code_git_commit_sha_before_evaluation": git_sha_before,
        "training_seasons": list(sorted(train_fm.meta["season"].unique().tolist())),
        "model_class": candidate["model_class"],
        "hyperparameters": candidate["hyperparameters"],
        "feature_list": list(train_fm.feature_names),
        "feature_count": len(train_fm.feature_names),
        "preprocessing": candidate["preprocessing"],
        "random_seed": RANDOM_SEED,
        "games": {
            "raw_season_games": int(raw_holdout_game_count),
            "eligible_games": int(eligible),
            "excluded_games": int(excluded),
            "exclusion_reason": (
                "tied games excluded from the binary classification target (home_score == away_score), "
                "the same rule applied to every development-window season in the walk-forward phase"
            ),
        },
        "class_balance": {
            "home_win_rate": round(float(y_true.mean()), 4) if eligible else None,
            "n_home_wins": int(y_true.sum()),
            "n_away_wins": int(eligible - y_true.sum()),
        },
        "prediction_distribution": {
            "min": round(float(np.min(y_prob)), 4) if eligible else None,
            "max": round(float(np.max(y_prob)), 4) if eligible else None,
            "mean": round(float(np.mean(y_prob)), 4) if eligible else None,
            "std": round(float(np.std(y_prob)), 4) if eligible else None,
            "quantiles": (
                {str(q): round(float(v), 4) for q, v in zip((0.1, 0.25, 0.5, 0.75, 0.9), np.quantile(y_prob, (0.1, 0.25, 0.5, 0.75, 0.9)))}
                if eligible else {}
            ),
        },
        "metrics": {**metrics.to_dict(), "expected_calibration_error": round(ece, 4)},
        "naive_baseline_metrics": {**naive_metrics.to_dict(), "expected_calibration_error": round(naive_ece, 4)},
        "consumption_statement": (
            f"NFL season {holdout_season} has now been evaluated as the final holdout for the certified "
            "candidate referenced above. It is PERMANENTLY CONSUMED as a fresh, untouched model-selection "
            "holdout and must never again be treated as such."
        ),
    }
    return artifact, prediction_records


def build_consumed_marker(artifact: dict, league: str, artifact_path: Path, artifact_sha256: str) -> dict:
    """Pure: the JSON body written to the consumed-marker file. Kept separate
    from `run()` so its shape is directly testable without any file I/O."""
    return {
        "status": "CONSUMED",
        "league": league,
        "holdout_season": artifact["holdout_season"],
        "consumed_at": artifact["evaluated_at"],
        "artifact_path": str(artifact_path),
        "artifact_sha256": artifact_sha256,
    }


def run(
    league: str = "NFL",
    db_file: str = DEFAULT_DB,
    *,
    certification_manifest_path: Path = CERTIFICATION_MANIFEST_PATH,
    consumed_marker_path: Path = CONSUMED_MARKER_PATH,
    artifact_path: Path = ARTIFACT_PATH,
    predictions_path: Path = PREDICTIONS_PATH,
) -> dict:
    guard_not_already_consumed(consumed_marker_path)

    candidate = load_certified_candidate(certification_manifest_path)
    candidate["_source_path"] = str(certification_manifest_path)
    assert_no_drift(candidate, db_file)

    git_sha_before = _git_commit_sha()
    certified_sha256 = _sha256_file(certification_manifest_path)

    # Training data only -- the normal, holdout-protected loading path.
    train_fm = load_development_matrix(db_file, league=league, seasons=DEVELOPMENT_SEASONS)

    # The ONLY call in this file with allow_holdout=True -- and the only
    # season it ever requests is FINAL_HOLDOUT_SEASON.
    holdout_fm = load_development_matrix(
        db_file, league=league, seasons=(FINAL_HOLDOUT_SEASON,), allow_holdout=True,
    )

    raw_count = _count_games_in_season(db_file, league, FINAL_HOLDOUT_SEASON)

    artifact, prediction_records = evaluate_candidate_on_holdout(
        train_fm=train_fm, holdout_fm=holdout_fm, candidate=candidate, git_sha_before=git_sha_before,
        raw_holdout_game_count=raw_count, certified_candidate_manifest_sha256=certified_sha256,
    )

    predictions_path = Path(predictions_path)
    predictions_path.parent.mkdir(parents=True, exist_ok=True)
    with predictions_path.open("w", encoding="utf-8") as fh:
        for rec in prediction_records:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    artifact["prediction_level_output_path"] = str(predictions_path)
    artifact["prediction_level_output_sha256"] = _sha256_file(predictions_path)
    artifact["prediction_level_output_n"] = len(prediction_records)

    artifact_path = Path(artifact_path)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    with artifact_path.open("w", encoding="utf-8") as fh:
        json.dump(artifact, fh, indent=2, sort_keys=True)

    consumed_marker = build_consumed_marker(artifact, league, artifact_path, _sha256_file(artifact_path))
    consumed_marker_path = Path(consumed_marker_path)
    consumed_marker_path.parent.mkdir(parents=True, exist_ok=True)
    with consumed_marker_path.open("w", encoding="utf-8") as fh:
        json.dump(consumed_marker, fh, indent=2, sort_keys=True)

    return artifact


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    artifact = run()
    logging.info("Holdout evaluation complete. Season %s is now CONSUMED.", artifact["holdout_season"])
    logging.info("Artifact: %s", ARTIFACT_PATH)
    logging.info("Consumed marker: %s", CONSUMED_MARKER_PATH)


if __name__ == "__main__":
    main()
