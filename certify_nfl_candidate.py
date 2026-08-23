"""Phase: NFL Model Diagnostics and Candidate Certification -- Priority 6.

Freezes the certified candidate's full configuration (model family, feature
list, preprocessing, training-window policy, dataset manifest, code SHA,
evaluation protocol) into a single reproducible JSON artifact, so the
eventual, separately-gated 2024 final-holdout evaluation runs against an
exact, already-locked configuration rather than one decided in the same
sitting as the holdout result.

This script performs no training, no evaluation, and never touches season
2024 -- it only reads the already-frozen dataset manifest and writes a
certification manifest describing decisions made in
docs/football_nfl_diagnostics_and_certification.md.
"""
from __future__ import annotations

import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.model_training.dataset import DEVELOPMENT_SEASONS, VALIDATION_SEASON, load_manifest
from sportsmodel.model_training.feature_families import all_family_features
from sportsmodel.model_training.models import RANDOM_SEED

OUT_PATH = Path("data") / "manifests" / "nfl_candidate_certification_v1.json"


def _git_commit_sha() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def build_certification_manifest() -> dict:
    dataset_manifest = load_manifest("NFL")
    feature_list = sorted(all_family_features())
    return {
        "certification_id": str(uuid.uuid4()),
        "certified_at": datetime.now(timezone.utc).isoformat(),
        "phase": "NFL Model Diagnostics and Candidate Certification",
        "league": "NFL",
        "certification_decision": "A",
        "certification_decision_meaning": (
            "The existing 30-feature logistic regression remains the candidate, "
            "unchanged. No feature family removed, no post-model calibration layer added."
        ),
        "model_family": "full_logistic_regression",
        "model_class": "sportsmodel.model_training.models.FullLogisticRegression",
        "hyperparameters": {"C": 1.0, "penalty": "l2", "max_iter": 2000},
        "feature_list": feature_list,
        "feature_count": len(feature_list),
        "preprocessing": {
            "imputation": "per-training-fold median imputation (sklearn SimpleImputer, keep_empty_features=True)",
            "missingness_indicators": "one binary __was_missing column per feature with any missingness in that training fold",
            "scaling": "none -- raw home-minus-away diffed feature magnitudes, L2-regularized logistic regression",
            "post_model_calibration": "none -- dev-only isotonic/Platt comparison on the validation season did not improve calibration (see report)",
        },
        "training_window_policy": {
            "type": "expanding chronological window",
            "starts_at_season": DEVELOPMENT_SEASONS[0],
            "development_seasons": list(DEVELOPMENT_SEASONS),
            "validation_season": VALIDATION_SEASON,
            "walk_forward_origins": "train on 2016..eval_season-1, evaluate on eval_season, for eval_season in 2019..2023",
        },
        "random_seed": RANDOM_SEED,
        "dataset_manifest_id": dataset_manifest["manifest_id"],
        "dataset_manifest_path": dataset_manifest["_path"],
        "dataset_feature_set_version": dataset_manifest["feature_set_version"],
        "code_git_commit_sha": _git_commit_sha(),
        "evaluation_protocol": {
            "primary_metric": "log_loss",
            "secondary_metrics": ["brier_score", "roc_auc", "accuracy", "calibration_table", "expected_calibration_error"],
            "excluded_metrics": ["ROI", "profit", "any betting/wagering metric"],
            "selection_rule": "must beat naive_base_rate on log_loss in every development-window origin, not merely on average",
        },
        "report_path": "docs/football_nfl_diagnostics_and_certification.md",
        "diagnostics_artifact_path": "data/experiments/nfl_diagnostics_report.json",
        "holdout_status": "2024 not evaluated; this manifest exists to make that evaluation reproducible when authorized",
    }


def main() -> None:
    manifest = build_certification_manifest()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
    print(f"Certification manifest written to {OUT_PATH}")


if __name__ == "__main__":
    main()
