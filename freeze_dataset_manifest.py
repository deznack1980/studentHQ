"""Priority 8 (docs/TRAINING_READINESS_10Y.md): freeze versioned, reproducible
NFL and NCAAF training-dataset manifests for the 2016-2025 window into
data/manifests/. Read-only against data/normalized/football.db -- writes
only the manifest JSON files. Does not train, tune, rank, or predict.
"""
from __future__ import annotations

import argparse

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.training_manifest import build_league_manifest, write_league_manifest

DEFAULT_DB = "data/normalized/football.db"
DEFAULT_VERSION = "v1"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-file", default=DEFAULT_DB)
    parser.add_argument("--dataset-version", default=DEFAULT_VERSION)
    args = parser.parse_args()

    for league in ("NFL", "NCAAF"):
        manifest = build_league_manifest(args.db_file, league=league, dataset_version=args.dataset_version)
        out_path = write_league_manifest(manifest)
        print(
            f"{league}: {out_path} | seasons={manifest.included_seasons} | "
            f"row_count={manifest.row_count} | quarantine_count={manifest.quarantine_count} | "
            f"features={len(manifest.feature_list)} | schema_v{manifest.canonical_schema_version} | "
            f"git={manifest.git_commit_sha}"
        )


if __name__ == "__main__":
    main()
