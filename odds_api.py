from __future__ import annotations

import logging
import time
from typing import Any, List

import requests

from config import AppConfig

BASE_URL = "https://api.the-odds-api.com/v4"
RETRYABLE_STATUSES = (429, 500, 502, 503, 504)


def _safe_error_detail(response: requests.Response | None) -> str:
    """Return provider error text without ever logging request URLs or credentials."""
    if response is None:
        return "no response"
    try:
        payload = response.json()
        if isinstance(payload, dict):
            code = payload.get("error_code") or payload.get("code")
            message = payload.get("message") or payload.get("error")
            parts = [str(x) for x in (code, message) if x]
            if parts:
                return " | ".join(parts)[:500]
    except (ValueError, TypeError):
        pass
    text = (response.text or "").strip().replace("\n", " ")
    return text[:500] if text else "no provider detail"


def probe_api_auth(cfg: AppConfig) -> tuple[bool, int | None, str]:
    """Validate ODDS_API_KEY using the lightweight /sports endpoint."""
    url = f"{BASE_URL}/sports/"
    try:
        response = requests.get(url, params={"apiKey": cfg.api_key}, timeout=cfg.request_timeout)
        if response.ok:
            return True, response.status_code, "authenticated"
        return False, response.status_code, _safe_error_detail(response)
    except requests.exceptions.RequestException as exc:
        return False, None, exc.__class__.__name__


def fetch_odds_for_sport(sport: str, cfg: AppConfig) -> List[dict[str, Any]]:
    url = f"{BASE_URL}/sports/{sport}/odds/"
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
            retryable = status in RETRYABLE_STATUSES

            if retryable and attempt < cfg.max_retries:
                backoff = 2 ** attempt
                logging.warning("%s | HTTP %s, retrying in %ss", sport, status, backoff)
                time.sleep(backoff)
                continue

            logging.error(
                "%s | request failed | status=%s | provider=%s",
                sport,
                status,
                _safe_error_detail(exc.response),
            )
            return []

        except requests.exceptions.RequestException as exc:
            if attempt < cfg.max_retries:
                backoff = 2 ** attempt
                logging.warning(
                    "%s | request error, retrying in %ss | type=%s",
                    sport,
                    backoff,
                    exc.__class__.__name__,
                )
                time.sleep(backoff)
                continue

            logging.error("%s | request failed | type=%s", sport, exc.__class__.__name__)
            return []

        finally:
            time.sleep(cfg.api_call_delay)

    return []


def fetch_scores_for_sport(
    sport: str,
    cfg: AppConfig,
    days_from: int = 3,
) -> List[dict[str, Any]]:
    """Fetch recent scores for settlement (The Odds API allows daysFrom 1-3)."""
    url = f"{BASE_URL}/sports/{sport}/scores/"
    params = {
        "apiKey": cfg.api_key,
        "daysFrom": max(1, min(int(days_from), 3)),
        "dateFormat": "iso",
    }

    for attempt in range(cfg.max_retries + 1):
        try:
            response = requests.get(url, params=params, timeout=cfg.request_timeout)
            response.raise_for_status()
            logging.info("%s scores | status=%s", sport, response.status_code)
            return response.json()
        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in RETRYABLE_STATUSES and attempt < cfg.max_retries:
                time.sleep(2 ** attempt)
                continue
            logging.error(
                "%s scores request failed | status=%s | provider=%s",
                sport,
                status,
                _safe_error_detail(exc.response),
            )
            return []
        except requests.exceptions.RequestException as exc:
            if attempt < cfg.max_retries:
                time.sleep(2 ** attempt)
                continue
            logging.error("%s scores request failed | type=%s", sport, exc.__class__.__name__)
            return []
        finally:
            time.sleep(cfg.api_call_delay)

    return []
