from __future__ import annotations

import argparse
import logging
import sqlite3

from config import load_config
from hq_sync import sync_hq_if_configured
from odds_api import fetch_scores_for_sport
from prediction_ledger import init_prediction_ledger, settle_completed_event


def _score_map(game: dict) -> dict[str, float]:
    return {
        str(item.get("name")): float(item.get("score"))
        for item in (game.get("scores") or [])
        if item.get("name") is not None and item.get("score") is not None
    }


def settle_sport(db_file: str, sport: str, cfg, days_from: int = 3) -> int:
    games = fetch_scores_for_sport(sport, cfg, days_from=days_from)
    total = 0
    with sqlite3.connect(db_file) as conn:
        tracked = {
            row[0]: row[1]
            for row in conn.execute(
                "SELECT provider_event_id, event_id FROM events WHERE sport = ?",
                (sport,),
            )
            if row[0]
        }

    for game in games:
        if not game.get("completed"):
            continue
        event_id = tracked.get(str(game.get("id")))
        if not event_id:
            continue
        scores = _score_map(game)
        home = str(game.get("home_team"))
        away = str(game.get("away_team"))
        if home not in scores or away not in scores:
            logging.warning("Completed event %s has incomplete scores", game.get("id"))
            continue
        total += settle_completed_event(
            db_file,
            event_id,
            scores[home],
            scores[away],
            provider_updated_at=game.get("last_update"),
        )
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description="Settle tracked paper predictions.")
    parser.add_argument("--days-from", type=int, default=3, choices=range(1, 4))
    args = parser.parse_args()
    cfg = load_config()
    init_prediction_ledger(cfg.db_file)
    total = sum(settle_sport(cfg.db_file, sport, cfg, args.days_from) for sport in cfg.sports)
    logging.info("Created %s new settlements", total)
    sync_hq_if_configured(cfg.db_file)


if __name__ == "__main__":
    main()
