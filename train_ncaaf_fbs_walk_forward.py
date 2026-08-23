"""NCAAF FBS-modeling-scope phase, Task 7: rerun the same 5-model walk-
forward family used for the original (mixed-population) NCAAF pass and for
NFL, now restricted to the FBS-vs-FBS-only canonical modeling population
(`SportsModel/model_training/ncaaf_population.py`).

Loads the full NCAAF development matrix through the normal, unmodified,
holdout-protected path (`load_development_matrix`), then applies the
FBS-vs-FBS eligibility filter to the *target games* only -- the underlying
feature values are unchanged (Task 6 of this phase tested, empirically, and
rejected restricting historical rolling stats to FBS-only prior games; see
docs/football_ncaaf_fbs_population_correction.md). Season 2024 is never
loaded, queried, or evaluated -- same `HoldoutProtectionError` guarantee as
every other training script in this codebase. No Odds API call, no bet.

Writes results to data/experiments/ncaaf_fbs_walk_forward_log.jsonl -- kept
separate from the original data/experiments/ncaaf_walk_forward_log.jsonl
(mixed population) so both remain available for comparison, neither
overwritten.
"""
from __future__ import annotations

import json
import logging

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.experiment_log import build_record
from sportsmodel.model_training.dataset import VALIDATION_SEASON, load_development_matrix
from sportsmodel.model_training.models import RANDOM_SEED, model_family
from sportsmodel.model_training.ncaaf_population import DEFAULT_CLASSIFICATION_PATH, filter_to_fbs_universe, load_classification
from sportsmodel.model_training.walk_forward import aggregate_metrics, run_walk_forward

DEFAULT_DB = "data/normalized/football.db"
LEAGUE = "NCAAF"
LOG_PATH = "data/experiments/ncaaf_fbs_walk_forward_log.jsonl"
EXCLUSION_REPORT_PATH = "data/experiments/ncaaf_fbs_exclusion_report.json"


def run(db_file: str = DEFAULT_DB) -> dict:
    fm = load_development_matrix(db_file, league=LEAGUE)
    classification = load_classification(DEFAULT_CLASSIFICATION_PATH)
    fbs_fm, exclusion_report = filter_to_fbs_universe(fm, db_file, classification)

    logging.info(
        "%s FBS-vs-FBS eligible: %s / %s total (excluded: %s)",
        LEAGUE, exclusion_report["eligible_games"], exclusion_report["total_input_games"], exclusion_report["excluded_games"],
    )
    with open(EXCLUSION_REPORT_PATH, "w", encoding="utf-8") as fh:
        json.dump({"classification_manifest_id": classification.manifest_id, **exclusion_report}, fh, indent=2, sort_keys=True)

    summary: dict[str, dict] = {}
    with open(LOG_PATH, "w", encoding="utf-8") as log_fh:
        for model in model_family():
            cls = type(model)
            results = run_walk_forward(lambda cls=cls: cls(), fbs_fm)

            validation_result = next((r for r in results if r.eval_season == VALIDATION_SEASON), None)
            for r in results:
                record = build_record(
                    league=LEAGUE, dataset_manifest_id=fbs_fm.manifest_id, dataset_manifest_path=fbs_fm.manifest_path,
                    feature_set_version=fbs_fm.feature_set_version, model_name=model.name, model_config=model.config,
                    train_seasons=list(r.train_seasons), eval_season=r.eval_season, random_seed=RANDOM_SEED,
                    metrics=r.metrics.to_dict(),
                )
                record_dict = record.to_dict()
                record_dict["population_scope"] = "fbs_vs_fbs_only"
                record_dict["classification_manifest_id"] = classification.manifest_id
                log_fh.write(json.dumps(record_dict, sort_keys=True) + "\n")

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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    run()
    logging.info("Done. Experiment log: %s", LOG_PATH)
    logging.info("Exclusion report: %s", EXCLUSION_REPORT_PATH)
    logging.info("Season 2024 (final holdout) was never loaded or evaluated in this run.")


if __name__ == "__main__":
    main()
