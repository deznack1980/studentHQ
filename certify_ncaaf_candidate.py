"""Phase: NCAAF FBS Model Diagnostics and Candidate Certification --
Priority 8.

Freezes the certified candidate's full configuration -- model family,
feature list, preprocessing, FBS population policy, historical
FBS-vs-FCS feature-history policy, training-window policy, dataset/
classification manifests, code SHA, evaluation protocol -- into a single
reproducible JSON artifact, mirroring certify_nfl_candidate.py. Performs no
training, no evaluation, and never touches season 2024.
"""
from __future__ import annotations

import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.data_pipeline.features import applicable_features
from sportsmodel.model_training.dataset import DEVELOPMENT_SEASONS, VALIDATION_SEASON, load_manifest
from sportsmodel.model_training.models import RANDOM_SEED
from sportsmodel.model_training.ncaaf_population import DEFAULT_CLASSIFICATION_PATH, load_classification

LEAGUE = "NCAAF"
OUT_PATH = Path("data") / "manifests" / "ncaaf_candidate_certification_v1.json"


def _git_commit_sha() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _sha256_file(path: Path) -> str:
    return __import__("hashlib").sha256(Path(path).read_bytes()).hexdigest()


def build_certification_manifest() -> dict:
    dataset_manifest = load_manifest(LEAGUE)
    classification = load_classification(DEFAULT_CLASSIFICATION_PATH)
    feature_list = sorted(fd.feature_name for fd in applicable_features(LEAGUE))
    return {
        "certification_id": str(uuid.uuid4()),
        "certified_at": datetime.now(timezone.utc).isoformat(),
        "phase": "NCAAF FBS Model Diagnostics and Candidate Certification",
        "league": LEAGUE,
        "certification_decision": "A",
        "certification_decision_meaning": (
            "full_logistic_regression, unchanged, is certified as the NCAAF candidate on the "
            "FBS-vs-FBS-only canonical population. No feature family removed, no post-model "
            "calibration layer added."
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
            "post_model_calibration": (
                "none -- dev-only isotonic/Platt comparison on the validation season showed only a marginal, "
                "non-repeatable improvement (isotonic: log loss 0.5922->0.5913 but ECE 0.0477->0.0522 worse; "
                "Platt: worse on every metric) -- not adopted, per the phase's repeatable-improvement bar"
            ),
        },
        "fbs_population_policy": {
            "eligibility_rule": "a game is model-eligible only when both home and away teams are classified 'fbs' for that exact season",
            "classification_source": "CFBD/cfbfastR home_division/away_division fields, season-scoped",
            "classification_manifest_id": classification.manifest_id,
            "classification_manifest_path": str(DEFAULT_CLASSIFICATION_PATH),
            "classification_manifest_sha256": _sha256_file(DEFAULT_CLASSIFICATION_PATH),
        },
        "historical_feature_history_policy": {
            "policy": "Policy B -- a team's historical rolling/team-form features use all of its prior games this season, including any against FCS/lower-division opponents",
            "tested_against": "Policy A (FBS-only prior-game history) -- Policy B won on 4/5 walk-forward origins and on the mean (0.6211 vs 0.6232 log loss); see docs/football_ncaaf_fbs_population_correction.md Section 6",
            "rationale": "excluding FBS-vs-FCS games from history shrinks the effective rolling-window sample without measurably reducing distortion",
        },
        "training_window_policy": {
            "type": "expanding chronological window",
            "starts_at_season": DEVELOPMENT_SEASONS[0],
            "development_seasons": list(DEVELOPMENT_SEASONS),
            "validation_season": VALIDATION_SEASON,
            "walk_forward_origins": "train on 2016..eval_season-1, evaluate on eval_season, for eval_season in 2019..2023 (FBS-vs-FBS games only)",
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
            "population_scope": "FBS-vs-FBS eligible games only",
        },
        "known_limitations": [
            "Efficiency/PBP-dependent features are 100% missing for 2022-2025 (no upstream cfbfastR PBP past 2021) -- "
            "coefficients for these features remain sign-stable across the PBP-present/absent transition, but their "
            "predictive contribution for 2022+ eval rows comes entirely from training-window seasons, not eval-row inputs.",
            "unknown_classification exclusions grow over time (12 in 2016 to 82 in 2023) -- confirmed to be non-NCAA "
            "programs (NAIA/junior college) with no conference data either, not a defect, and confirmed to never "
            "include a known FBS or FCS program (see data/experiments/ncaaf_unknown_classification_audit.json).",
        ],
        "report_path": "docs/football_ncaaf_diagnostics_and_certification.md",
        "diagnostics_artifact_path": "data/experiments/ncaaf_diagnostics_report.json",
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
