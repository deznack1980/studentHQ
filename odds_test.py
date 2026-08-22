"""SportsModel odds-feed smoke test.

Uses the same configuration loader and API client as production.
Credential source: ODDS_API_KEY environment variable only.
"""
from __future__ import annotations

import logging
import sys

from config import load_config
from odds_api import fetch_odds_for_sport, probe_api_auth


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler()],
        force=True,
    )


def main() -> int:
    configure_logging()
    try:
        cfg = load_config()
    except (FileNotFoundError, ValueError) as exc:
        logging.error("Configuration error: %s", exc)
        return 2

    logging.info("Validating odds provider authentication...")
    authenticated, status, detail = probe_api_auth(cfg)
    if not authenticated:
        logging.error(
            "Odds provider authentication failed | status=%s | provider=%s",
            status,
            detail,
        )
        logging.error(
            "Sports scan aborted. Check the active ODDS_API_KEY credential/account; "
            "no league requests were sent."
        )
        return 3

    logging.info("Odds provider authentication successful | status=%s", status)

    total_games = 0
    successful_sports = 0
    for sport in cfg.sports:
        logging.info("Scanning %s...", sport)
        games = fetch_odds_for_sport(sport, cfg)
        if not games:
            logging.info("%s | games=0", sport)
            continue
        successful_sports += 1
        total_games += len(games)
        logging.info("%s | games=%s", sport, len(games))

    logging.info(
        "Smoke test complete | sports_with_games=%s/%s | games=%s",
        successful_sports,
        len(cfg.sports),
        total_games,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
