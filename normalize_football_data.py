from __future__ import annotations

import argparse
import glob
import logging
from pathlib import Path

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.data_pipeline.normalize import nfl, ncaaf
from sportsmodel.data_pipeline.normalize.quarantine import quarantine_counts
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema

DEFAULT_DB = str(Path("data") / "normalized" / "football.db")


def _latest(pattern: str) -> str | None:
    matches = sorted(glob.glob(pattern))
    return matches[-1] if matches else None


def _all(pattern: str) -> list[str]:
    return sorted(glob.glob(pattern))


def run_nfl(db_file: str) -> None:
    summaries = []
    games = _latest("data/raw/nfl/schedules_results/*games.csv")
    if games:
        summaries.append(nfl.normalize_games(db_file, games))
    # Season-scoped dataset types: one raw file per season (2016-2025 after the
    # TRAINING_READINESS_10Y backfill), each ON CONFLICT-upserted by a
    # season-qualified key, so every file must be normalized, not just the
    # newest -- `_latest()` would silently drop 9 of the 10 backfilled seasons.
    for rosters in _all("data/raw/nfl/rosters/*.csv"):
        summaries.append(nfl.normalize_rosters(db_file, rosters))
    for plays in _all("data/raw/nfl/play_by_play/*.csv"):
        summaries.append(nfl.normalize_plays(db_file, plays))
    for player_stats in _all("data/raw/nfl/player_stats/*.csv"):
        summaries.append(nfl.normalize_player_game_stats(db_file, player_stats))
    for snaps in _all("data/raw/nfl/snap_counts/*.csv"):
        summaries.append(nfl.normalize_snap_counts(db_file, snaps))
    for injuries in _all("data/raw/nfl/injuries/*.csv"):
        summaries.append(nfl.normalize_injuries(db_file, injuries))
    for depth_charts in _all("data/raw/nfl/depth_charts/*.csv"):
        summaries.append(nfl.normalize_depth_charts(db_file, depth_charts))
    summaries.append(nfl.derive_team_game_stats(db_file))
    for s in summaries:
        logging.info("NFL %-20s read=%-8s normalized=%-8s quarantined=%s",
                     s.entity, s.rows_read, s.rows_normalized, s.rows_quarantined)


def run_ncaaf(db_file: str) -> None:
    summaries = []
    for schedule_file in _all("data/raw/ncaaf/schedules_results/*.csv"):
        summaries.append(ncaaf.normalize_games(db_file, schedule_file))
    for rosters in _all("data/raw/ncaaf/rosters/*.csv"):
        summaries.append(ncaaf.normalize_rosters(db_file, rosters))
    for plays in _all("data/raw/ncaaf/play_by_play/*.parquet"):
        summaries.append(ncaaf.normalize_plays(db_file, plays))
    for player_stats in _all("data/raw/ncaaf/player_stats/*.csv"):
        summaries.append(ncaaf.normalize_player_game_stats(db_file, player_stats))
    summaries.append(ncaaf.derive_team_game_stats(db_file))
    for s in summaries:
        logging.info("NCAAF %-20s read=%-8s normalized=%-8s quarantined=%s",
                     s.entity, s.rows_read, s.rows_normalized, s.rows_quarantined)


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize already-ingested raw NFL/NCAAF data into the canonical schema.")
    parser.add_argument("--league", choices=["NFL", "NCAAF"], default=None)
    parser.add_argument("--db-file", default=DEFAULT_DB)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    Path(args.db_file).parent.mkdir(parents=True, exist_ok=True)
    applied = apply_normalization_schema(args.db_file)
    logging.info("Normalization schema migrations applied: %s", applied)

    if args.league in (None, "NFL"):
        run_nfl(args.db_file)
    if args.league in (None, "NCAAF"):
        run_ncaaf(args.db_file)

    logging.info("Quarantine counts by entity:reason -> %s", quarantine_counts(args.db_file))


if __name__ == "__main__":
    main()
