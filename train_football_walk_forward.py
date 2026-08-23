"""Phase: Football Model Training & Walk-Forward Validation (NFL first).

Loads the frozen 2016-2025 manifest, runs the small controlled model family
through chronological walk-forward evaluation across the development window
(2016-2022 training origins, 2019-2023 eval seasons), selects a candidate
using 2023 (the designated validation season), and writes every experiment
to data/experiments/<league>_walk_forward_log.jsonl.

Season 2024 (the final holdout) is never loaded here -- see
SportsModel/model_training/dataset.py's HoldoutProtectionError. This script
does not train, evaluate, or even query anything for 2024, and does not
promote a model or place any bet. It ends with a recommendation, not a
production decision.
"""
from __future__ import annotations

import argparse
import logging

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.experiment_log import append_record, build_record
from sportsmodel.model_training.dataset import VALIDATION_SEASON, load_development_matrix
from sportsmodel.model_training.models import RANDOM_SEED, model_family
from sportsmodel.model_training.walk_forward import aggregate_metrics, run_walk_forward

DEFAULT_DB = "data/normalized/football.db"


def run(league: str, db_file: str = DEFAULT_DB) -> dict:
    fm = load_development_matrix(db_file, league=league)
    logging.info(
        "%s development matrix: %s games, %s features, manifest=%s",
        league, len(fm.X), len(fm.feature_names), fm.manifest_id,
    )

    summary: dict[str, dict] = {}
    for model in model_family():
        cls = type(model)
        results = run_walk_forward(lambda cls=cls: cls(), fm)

        validation_result = next((r for r in results if r.eval_season == VALIDATION_SEASON), None)
        for r in results:
            record = build_record(
                league=league, dataset_manifest_id=fm.manifest_id, dataset_manifest_path=fm.manifest_path,
                feature_set_version=fm.feature_set_version, model_name=model.name, model_config=model.config,
                train_seasons=list(r.train_seasons), eval_season=r.eval_season, random_seed=RANDOM_SEED,
                metrics=r.metrics.to_dict(),
            )
            append_record(record)

        summary[model.name] = {
            "config": model.config,
            "walk_forward_aggregate": aggregate_metrics(results),
            "validation_2023": validation_result.metrics.to_dict() if validation_result else None,
        }
        logging.info(
            "%-34s | 2023 log_loss=%s brier=%s auc=%s acc=%s",
            model.name,
            validation_result.metrics.log_loss if validation_result else "n/a",
            validation_result.metrics.brier_score if validation_result else "n/a",
            validation_result.metrics.roc_auc if validation_result else "n/a",
            validation_result.metrics.accuracy if validation_result else "n/a",
        )

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--league", choices=["NFL", "NCAAF"], default="NFL")
    parser.add_argument("--db-file", default=DEFAULT_DB)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    summary = run(args.league, args.db_file)
    logging.info("Done. Experiment log: data/experiments/%s_walk_forward_log.jsonl", args.league.lower())
    logging.info("Season 2024 (final holdout) was never loaded or evaluated in this run.")
    return summary


if __name__ == "__main__":
    main()
