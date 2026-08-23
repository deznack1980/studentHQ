from __future__ import annotations

import json
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sportsmodel.prediction_ledger import performance_summary

DEFAULT_HQ_URL = "https://sportsmodel-hq.deznack.chatgpt.site"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_hq_payload(db_file: str) -> dict[str, Any]:
    """Build HQ from the canonical prediction ledger only."""
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row
        prediction_rows = conn.execute(
            """
            SELECT prediction_id, league_id, event_id, provider_event_id,
                   commence_time, home_team, away_team, market, selection, point,
                   offered_odds, bookmaker, model_probability, market_probability,
                   edge_pct, confidence_score, recommendation, model_name,
                   model_version, prediction_time, data_mode, source_type,
                   is_published, publish_channel, public_slug, status, result,
                   pnl_units, closing_odds, clv_pct, settled_at
            FROM predictions
            ORDER BY prediction_time DESC
            LIMIT 5000
            """
        ).fetchall()

        latest_scan = conn.execute(
            """
            SELECT run_time, total_games, total_best_line_rows, total_signal_rows
            FROM scans ORDER BY run_time DESC LIMIT 1
            """
        ).fetchone()

    picks = [
        {
            "predictionId": row["prediction_id"],
            "league": row["league_id"],
            "eventId": row["event_id"],
            "providerEventId": row["provider_event_id"],
            "commenceTime": row["commence_time"],
            "homeTeam": row["home_team"],
            "awayTeam": row["away_team"],
            "market": row["market"],
            "selection": row["selection"],
            "point": row["point"],
            "entryOdds": row["offered_odds"],
            "bookmaker": row["bookmaker"],
            "modelProbability": row["model_probability"],
            "marketProbability": row["market_probability"],
            "edgePct": row["edge_pct"],
            "confidenceScore": row["confidence_score"],
            "recommendation": row["recommendation"],
            "modelName": row["model_name"],
            "modelVersion": row["model_version"],
            "predictionTime": row["prediction_time"],
            "dataMode": row["data_mode"],
            "sourceType": row["source_type"],
            "isPublished": bool(row["is_published"]),
            "publishChannel": row["publish_channel"],
            "publicSlug": row["public_slug"],
            "status": row["status"],
            "result": row["result"],
            "pnlUnits": row["pnl_units"],
            "closingOdds": row["closing_odds"],
            "clvPct": row["clv_pct"],
            "settledAt": row["settled_at"],
        }
        for row in prediction_rows
    ]

    provider_status = [{
        "provider": "The Odds API",
        "status": "LIVE" if latest_scan else "WAITING",
        "detail": (
            f"{latest_scan['total_games']} games, {latest_scan['total_best_line_rows']} snapshots"
            if latest_scan else "No completed scan"
        ),
    }]

    return {
        "source": "sportsmodel-canonical-ledger",
        "generatedAt": _utc_now(),
        "providerStatus": provider_status,
        "performance": {
            "livePaper": performance_summary(db_file, data_mode="live_paper"),
            "published": performance_summary(db_file, published_only=True),
        },
        "picks": picks,
    }


def push_hq_payload(base_url: str, token: str, payload: dict[str, Any], timeout: int = 30, sites_token: str | None = None) -> dict[str, Any]:
    endpoint = f"{base_url.rstrip('/')}/api/hq/ingest"
    if not endpoint.startswith("https://"):
        raise ValueError("SPORTSMODEL_HQ_URL must use HTTPS")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "SportsModel-HQ-Sync/2.0",
    }
    if sites_token:
        headers["OAI-Sites-Authorization"] = f"Bearer {sites_token}"
    request = Request(endpoint, data=json.dumps(payload, separators=(",", ":")).encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {"ok": True}
    except HTTPError as exc:
        raise RuntimeError(f"SportsModel HQ rejected the sync with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError("SportsModel HQ could not be reached") from exc


def sync_hq_if_configured(db_file: str) -> bool:
    base_url = os.environ.get("SPORTSMODEL_HQ_URL", DEFAULT_HQ_URL).strip()
    token = os.environ.get("SPORTSMODEL_HQ_TOKEN", "").strip()
    sites_token = os.environ.get("SPORTSMODEL_HQ_SITES_TOKEN", "").strip()
    if not token:
        logging.info("SportsModel HQ sync skipped: bridge is not configured")
        return False
    try:
        payload = build_hq_payload(db_file)
        result = push_hq_payload(base_url, token, payload, sites_token=sites_token)
        logging.info("SportsModel HQ sync complete | picks=%s | accepted=%s", len(payload["picks"]), result.get("pickCount", len(payload["picks"])))
        return True
    except Exception:
        logging.exception("SportsModel HQ sync failed; model run remains complete")
        return False
