from __future__ import annotations

import argparse
import logging

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.data_pipeline import iter_configured_sources
from sportsmodel.data_pipeline.hf_ingest import ingest_hf_file

from config import load_config


def run(league: str | None, dataset_type: str | None, status: str | None, use_db: bool) -> int:
    cfg = load_config() if use_db else None
    db_file = cfg.db_file if cfg else None
    count = 0
    for entry in iter_configured_sources(league=league, dataset_type=dataset_type, status=status):
        logging.info("Ingesting %s/%s from %s (%s)", entry.league, entry.dataset_type, entry.repo_id, entry.status)
        try:
            provenance, audit_report = ingest_hf_file(entry, db_file=db_file)
        except Exception:
            logging.exception("Ingestion failed for %s/%s", entry.repo_id, entry.filename)
            continue
        logging.info(
            "Ingested %s | rows=%s | trust=%s -> data/raw/%s/%s/%s",
            entry.repo_id, provenance.row_count, provenance.trust_status,
            entry.league.lower(), entry.dataset_type, provenance.file_name,
        )
        if audit_report is not None:
            logging.info(
                "Audit: %s rows, %s cols, %s duplicate rows, %s potential leakage columns",
                audit_report.row_count, audit_report.column_count,
                audit_report.duplicate_row_count, len(audit_report.potential_leakage_columns),
            )
        elif provenance.notes and "AUDIT FAILED" in provenance.notes:
            logging.warning("Audit could not run for %s (raw file + provenance were still saved): %s",
                             entry.repo_id, provenance.notes.splitlines()[-1])
        count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest configured Hugging Face NFL/NCAAF datasets into the immutable raw data store."
    )
    parser.add_argument("--league", choices=["NFL", "NCAAF"], default=None)
    parser.add_argument("--dataset-type", default=None, help="e.g. schedules_results, rosters, play_by_play")
    parser.add_argument("--status", choices=["unverified", "trusted", "rejected"], default=None)
    parser.add_argument(
        "--no-db", action="store_true",
        help="Skip logging to the canonical data_ingestion_runs table (no config.yaml/ODDS_API_KEY needed).",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    count = run(args.league, args.dataset_type, args.status, use_db=not args.no_db)
    logging.info("Done | datasets ingested=%s", count)


if __name__ == "__main__":
    main()
