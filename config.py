from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List
import yaml


@dataclass(frozen=True)
class AppConfig:
    api_key: str
    sports: List[str]
    region: str
    markets: str
    odds_format: str

    watch_threshold: float
    bet_threshold: float

    min_odds: int
    max_odds: int

    min_minutes_ahead: int
    max_retries: int
    request_timeout: int
    api_call_delay: float

    keep_one_side_per_market: bool
    max_report_rows: int
    save_diagnostics_sheet: bool

    min_books_required: int
    min_edge_for_signal: float
    movement_bonus_weight: float
    disagreement_bonus_weight: float

    output_file: str
    db_file: str
    log_file: str


def _clean_api_key(value: str | None) -> str:
    if value is None:
        return ""
    return value.strip().strip('"').strip("'").strip()


def _load_odds_api_key() -> str:
    """Load the one authoritative credential source: ODDS_API_KEY."""
    api_key = _clean_api_key(os.environ.get("ODDS_API_KEY"))
    if not api_key:
        raise ValueError(
            "ODDS_API_KEY environment variable not set. "
            "SportsModel does not read API_KEY.txt or config.yaml for secrets."
        )
    if any(ch.isspace() for ch in api_key):
        raise ValueError("ODDS_API_KEY contains whitespace and is not valid.")
    return api_key


def load_config(config_file: str = "config.yaml") -> AppConfig:
    try:
        with open(config_file, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Missing config file: {config_file}") from exc

    api_key = _load_odds_api_key()

    return AppConfig(
        api_key=api_key,
        sports=raw.get("sports", [
            "baseball_mlb",
            "basketball_nba",
            "basketball_wnba",
            "icehockey_nhl",
        ]),
        region=raw.get("region", "us"),
        markets=raw.get("markets", "h2h,spreads,totals"),
        odds_format=raw.get("odds_format", "american"),

        watch_threshold=float(raw.get("watch_threshold", 1.0)),
        bet_threshold=float(raw.get("bet_threshold", 2.0)),

        min_odds=int(raw.get("min_odds", -300)),
        max_odds=int(raw.get("max_odds", 500)),

        min_minutes_ahead=int(raw.get("min_minutes_ahead", 5)),
        max_retries=int(raw.get("max_retries", 2)),
        request_timeout=int(raw.get("request_timeout", 30)),
        api_call_delay=float(raw.get("api_call_delay", 1.0)),

        keep_one_side_per_market=bool(raw.get("keep_one_side_per_market", True)),
        max_report_rows=int(raw.get("max_report_rows", 10)),
        save_diagnostics_sheet=bool(raw.get("save_diagnostics_sheet", True)),

        min_books_required=int(raw.get("min_books_required", 3)),
        min_edge_for_signal=float(raw.get("min_edge_for_signal", 0.75)),
        movement_bonus_weight=float(raw.get("movement_bonus_weight", 0.15)),
        disagreement_bonus_weight=float(raw.get("disagreement_bonus_weight", 0.10)),

        output_file=raw.get("output_file", "value_bets.xlsx"),
        db_file=raw.get("db_file", "sports_intelligence.db"),
        log_file=raw.get("log_file", "sports_engine.log"),
    )
