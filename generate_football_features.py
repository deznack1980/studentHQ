from __future__ import annotations

import argparse
import logging
import sqlite3
from contextlib import closing

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION, compute_features_for_team
from sportsmodel.data_pipeline.feature_store import FeatureStoreRow, LeakageRejectedError, write_feature_store_rows

DEFAULT_DB = "data/normalized/football.db"

# Bounded historical target for this phase, per docs/TRAINING_READINESS_10Y.md:
# 2016-2025 inclusive. Games outside this window may still exist in the
# normalized `games` table (e.g. as lookback history for a 2016 target game,
# or 2026 forward/out-of-sample data) but must never themselves become
# target/training rows -- 2026 is forward-validation-only, never trained on.
TARGET_SEASON_MIN = 2016
TARGET_SEASON_MAX = 2025


def _target_games(db_file: str, league: str) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(db_file, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT game_id, season, home_team_id, away_team_id, commence_time FROM games "
            "WHERE league_id = ? AND season BETWEEN ? AND ? ORDER BY commence_time",
            (league, TARGET_SEASON_MIN, TARGET_SEASON_MAX),
        ).fetchall()


def generate_for_league(db_file: str, league: str) -> tuple[int, int, int]:
    """One row per team per game (per docs/FOOTBALL_FEATURE_PHASE.md). Returns
    (games_processed, feature_rows_written, rows_rejected_by_writer)."""
    games = _target_games(db_file, league)
    games_processed = 0
    rows_written = 0
    rows_rejected = 0

    for i, g in enumerate(games):
        if i % 500 == 0:
            logging.info("%s progress: %s/%s games", league, i, len(games))
        for team_id, opponent_id in ((g["home_team_id"], g["away_team_id"]), (g["away_team_id"], g["home_team_id"])):
            computed = compute_features_for_team(
                db_file, league=league, target_game_id=g["game_id"], target_team_id=team_id,
                opponent_team_id=opponent_id, season=g["season"], data_cutoff_at=g["commence_time"],
            )
            store_rows = [
                FeatureStoreRow(
                    feature_set_version=FEATURE_SET_VERSION, league=league, target_game_id=g["game_id"],
                    target_team_id=team_id, opponent_team_id=opponent_id, data_cutoff_at=g["commence_time"],
                    feature_name=f.name, feature_value=f.value, source_entity=f.source_entity,
                    source_known_at=f.source_known_at, eligibility_class=f.eligibility_class,
                    transformation_name="football_feature_set_v1", transformation_version="v1",
                )
                for f in computed
            ] + [
                FeatureStoreRow(
                    feature_set_version=FEATURE_SET_VERSION, league=league, target_game_id=g["game_id"],
                    target_team_id=team_id, opponent_team_id=opponent_id, data_cutoff_at=g["commence_time"],
                    feature_name=f"{f.name}__missing_reason", feature_value=f.missing_reason,
                    source_entity=f.source_entity, source_known_at=f.source_known_at,
                    eligibility_class=f.eligibility_class,
                    transformation_name="football_feature_set_v1", transformation_version="v1",
                )
                for f in computed if f.missing_reason is not None
            ]
            try:
                rows_written += write_feature_store_rows(db_file, store_rows)
            except LeakageRejectedError:
                logging.exception("Leakage rejected for %s / %s -- this must never happen; investigate", g["game_id"], team_id)
                rows_rejected += len(store_rows)
        games_processed += 1

    return games_processed, rows_written, rows_rejected


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate SportsModel Football Feature Set v1 rows for NFL/NCAAF.")
    parser.add_argument("--league", choices=["NFL", "NCAAF"], default=None)
    parser.add_argument("--db-file", default=DEFAULT_DB)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    leagues = [args.league] if args.league else ["NFL", "NCAAF"]
    for league in leagues:
        games_processed, rows_written, rows_rejected = generate_for_league(args.db_file, league)
        logging.info(
            "%s: %s games processed (%s team-game rows), %s feature_store rows written, %s rejected",
            league, games_processed, games_processed * 2, rows_written, rows_rejected,
        )


if __name__ == "__main__":
    main()
