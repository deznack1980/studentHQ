from __future__ import annotations

import logging
import time
from typing import Any, List

import requests

from config import AppConfig


def fetch_odds_for_sport(sport: str, cfg: AppConfig) -> List[dict[str, Any]]:
    url = f"https://api.the-odds-api.com/v4/sports/{sport}/odds/"
    params = {
        "apiKey": cfg.api_key,
        "regions": cfg.region,
        "markets": cfg.markets,
        "oddsFormat": cfg.odds_format,
    }

    for attempt in range(cfg.max_retries + 1):
        try:
            response = requests.get(url, params=params, timeout=cfg.request_timeout)
            response.raise_for_status()
            logging.info("%s | status=%s", sport, response.status_code)
            return response.json()

        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            retryable = status in (429, 500, 502, 503, 504)

            if retryable and attempt < cfg.max_retries:
                backoff = 2 ** attempt
                logging.warning("%s | HTTP %s, retrying in %ss", sport, status, backoff)
                time.sleep(backoff)
                continue

            logging.error("%s | request failed: %s", sport, exc)
            return []

        except requests.exceptions.RequestException as exc:
            if attempt < cfg.max_retries:
                backoff = 2 ** attempt
                logging.warning("%s | request error, retrying in %ss: %s", sport, backoff, exc)
                time.sleep(backoff)
                continue

            logging.error("%s | request failed: %s", sport, exc)
            return []

        finally:
            time.sleep(cfg.api_call_delay)

    return []