from __future__ import annotations

import argparse
import logging

from config import load_config
from database import init_db
from hq_sync import sync_hq_if_configured
from odds_api import fetch_scores_for_sport
from sportsmodel.prediction_ledger import settle_provider_event


def _score_map(game: dict) -> dict[str, float]:
    return {
        str(item.get("name")): float(item.get("score"))
        for item in (game.get("scores") or [])
        if item.get("name") is not None and item.get("score") is not None
    }


def settle_sport(db_file: str, sport: str, cfg, days_from: int = 3) -> int:
    games = fetch_scores_for_sport(sport, cfg, days_from=days_from)
    total = 0
    for game in games:
        if not game.get("completed"):
            continue
        provider_event_id = str(game.get("id") or "")
        if not provider_event_id:
            continue
        scores = _score_map(game)
        home = str(game.get("home_team"))
        away = str(game.get("away_team"))
        if home not in scores or away not in scores:
            logging.warning("Completed event %s has incomplete scores", provider_event_id)
            continue
        total += settle_provider_event(
            db_file,
            provider_event_id,
            home,
            away,
            scores[home],
            scores[away],
        )
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description="Settle canonical SportsModel live/published predictions.")
    parser.add_argument("--days-from", type=int, default=3, choices=range(1, 4))
    args = parser.parse_args()
    cfg = load_config()
    init_db(cfg.db_file)
    total = sum(settle_sport(cfg.db_file, sport, cfg, args.days_from) for sport in cfg.sports)
    logging.info("Settled %s canonical predictions", total)
    sync_hq_if_configured(cfg.db_file)


if __name__ == "__main__":
    main()
