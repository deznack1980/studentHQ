from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sportsmodel.leagues import list_leagues

DEFAULT_HQ_URL = "https://sportsmodel-hq.deznack.chatgpt.site"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _league_by_sport() -> dict[str, str]:
    return {
        league.odds_api_key: league.code
        for league in list_leagues(active_only=False)
    }


def build_hq_payload(db_file: str) -> dict[str, Any]:
    """Build the read-only HQ snapshot from the canonical prediction ledger."""
    league_by_sport = _league_by_sport()
    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        prediction_rows = conn.execute(
            """
            SELECT
                p.prediction_id,
                p.event_id,
                p.market,
                p.selection,
                p.point,
                p.entry_odds,
                p.entry_bookmaker,
                p.model_probability,
                p.market_probability,
                p.edge_pct,
                p.signal_tier,
                p.first_seen_at,
                p.last_seen_at,
                p.observation_count,
                e.sport,
                e.commence_time,
                e.home_team,
                e.away_team,
                s.result AS settlement_result,
                s.pnl_units,
                s.settled_at
            FROM predictions p
            JOIN events e ON e.event_id = p.event_id
            LEFT JOIN settlements s ON s.prediction_id = p.prediction_id
            ORDER BY p.first_seen_at DESC
            LIMIT 5000
            """
        ).fetchall()

        latest_scan = conn.execute(
            """
            SELECT run_time, total_games, total_best_line_rows, total_signal_rows
            FROM scans
            ORDER BY run_time DESC
            LIMIT 1
            """
        ).fetchone()

        sportsdataio_run = conn.execute(
            """
            SELECT completed_at, status, rows_received
            FROM data_ingestion_runs
            WHERE provider = 'sportsdataio'
            ORDER BY started_at DESC
            LIMIT 1
            """
        ).fetchone()

    picks = [
        {
            "predictionId": row["prediction_id"],
            "eventId": row["event_id"],
            "league": league_by_sport.get(row["sport"], str(row["sport"]).upper()),
            "sport": row["sport"],
            "commenceTime": row["commence_time"],
            "homeTeam": row["home_team"],
            "awayTeam": row["away_team"],
            "market": row["market"],
            "selection": row["selection"],
            "point": row["point"],
            "entryOdds": row["entry_odds"],
            "bookmaker": row["entry_bookmaker"],
            "modelProbability": row["model_probability"],
            "marketProbability": row["market_probability"],
            "edgePct": row["edge_pct"],
            "signalTier": row["signal_tier"],
            "firstSeenAt": row["first_seen_at"],
            "lastSeenAt": row["last_seen_at"],
            "observationCount": row["observation_count"],
            "settlementResult": row["settlement_result"],
            "pnlUnits": row["pnl_units"],
            "settledAt": row["settled_at"],
        }
        for row in prediction_rows
    ]

    provider_status: list[dict[str, str]] = []
    if latest_scan:
        provider_status.append(
            {
                "provider": "The Odds API",
                "status": "LIVE",
                "detail": (
                    f"{latest_scan['total_games']} games, "
                    f"{latest_scan['total_best_line_rows']} snapshots"
                ),
            }
        )
    else:
        provider_status.append(
            {"provider": "The Odds API", "status": "WAITING", "detail": "No completed scan"}
        )

    if sportsdataio_run:
        provider_status.append(
            {
                "provider": "SportsDataIO",
                "status": "LIVE" if sportsdataio_run["status"] == "succeeded" else sportsdataio_run["status"].upper(),
                "detail": f"{sportsdataio_run['rows_received']} rows",
            }
        )
    else:
        provider_status.append(
            {"provider": "SportsDataIO", "status": "PENDING", "detail": "Sprint 2 ingestion not started"}
        )

    return {
        "source": "sportsmodel-sqlite-ledger",
        "generatedAt": _utc_now(),
        "providerStatus": provider_status,
        "picks": picks,
    }


def push_hq_payload(\n    base_url: str,\n    token: str,\n    payload: dict[str, Any],\n    timeout: int = 30,\n    sites_token: str | None = None,\n) -> dict[str, Any]:
    endpoint = f"{base_url.rstrip('/')}/api/hq/ingest"
    if not endpoint.startswith("https://"):
        raise ValueError("SPORTSMODEL_HQ_URL must use HTTPS")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "SportsModel-HQ-Sync/1.0",
    }
    if sites_token:
        headers["OAI-Sites-Authorization"] = f"Bearer {sites_token}"

    request = Request(
        endpoint,
        data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {"ok": True}
    except HTTPError as exc:
        raise RuntimeError(f"SportsModel HQ rejected the sync with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError("SportsModel HQ could not be reached") from exc


def sync_hq_if_configured(db_file: str) -> bool:
    """Push to HQ when configured; never make a successful model scan fail."""
    base_url = os.environ.get("SPORTSMODEL_HQ_URL", DEFAULT_HQ_URL).strip()
    token = os.environ.get("SPORTSMODEL_HQ_TOKEN", "").strip()
    sites_token = os.environ.get("SPORTSMODEL_HQ_SITES_TOKEN", "").strip()
    if not token:
        logging.info("SportsModel HQ sync skipped: bridge is not configured")
        return False
    try:
        payload = build_hq_payload(db_file)
        result = push_hq_payload(base_url, token, payload, sites_token=sites_token)
        logging.info(
            "SportsModel HQ sync complete | picks=%s | accepted=%s",
            len(payload["picks"]),
            result.get("pickCount", len(payload["picks"])),
        )
        return True
    except Exception:
        logging.exception("SportsModel HQ sync failed; model run remains complete")
        return False
