from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from statistics import mean
from typing import Any, Dict, List, Optional

from config import AppConfig


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_future_event(commence_time: Optional[str], min_minutes_ahead: int) -> bool:
    event_dt = parse_iso_datetime(commence_time)
    if event_dt is None:
        return False

    now_dt = datetime.now(timezone.utc)
    return (event_dt - now_dt).total_seconds() > (min_minutes_ahead * 60)


def american_to_prob(odds: Optional[int]) -> Optional[float]:
    if odds is None:
        return None

    if odds > 0:
        return 100 / (odds + 100)

    return abs(odds) / (abs(odds) + 100)


def remove_vig_two_way(prob_a: float, prob_b: float) -> tuple[float, float]:
    total = prob_a + prob_b
    if total == 0:
        return prob_a, prob_b
    return prob_a / total, prob_b / total


def normalize_point(point: Any) -> Optional[float]:
    if point is None:
        return None

    try:
        return float(point)
    except (TypeError, ValueError):
        return None


def build_event_id(sport: str, home_team: str, away_team: str, commence_time: str) -> str:
    raw = f"{sport}::{away_team}::{home_team}::{commence_time}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def odds_in_allowed_range(odds: Optional[int], cfg: AppConfig) -> bool:
    if odds is None:
        return False
    return cfg.min_odds <= odds <= cfg.max_odds


def classify_signal(edge_pct: Optional[float], cfg: AppConfig) -> str:
    if edge_pct is None:
        return "NONE"
    if edge_pct >= cfg.bet_threshold:
        return "BET"
    if edge_pct >= cfg.watch_threshold:
        return "WATCH"
    return "NONE"


def calculate_edge(
    fair_prob: Optional[float],
    implied_prob: Optional[float],
    move_from_open: Optional[int] = None,
    disagreement_bonus: float = 0.0,
) -> Optional[float]:
    if fair_prob is None or implied_prob is None:
        return None

    base_edge = (fair_prob - implied_prob) * 100
    movement_adjustment = 0.0

    if move_from_open is not None:
        if move_from_open >= 20:
            movement_adjustment = 0.50
        elif move_from_open >= 10:
            movement_adjustment = 0.25
        elif move_from_open <= -20:
            movement_adjustment = -0.50
        elif move_from_open <= -10:
            movement_adjustment = -0.25

    final_edge = base_edge + movement_adjustment + disagreement_bonus
    return round(final_edge, 2)


def _market_outcome_key(outcome_name: str, point: Optional[float], market_key: str) -> str:
    if market_key == "h2h":
        return str(outcome_name)
    return f"{outcome_name}|{point}"


def _collect_no_vig_probs(
    bookmakers: List[dict],
    market_key: str,
    cfg: AppConfig,
) -> Dict[str, List[float]]:
    grouped: Dict[str, List[float]] = {}

    for bookmaker in bookmakers:
        for market in bookmaker.get("markets", []):
            if market.get("key") != market_key:
                continue

            outcomes = market.get("outcomes", [])
            if len(outcomes) != 2:
                continue

            o1, o2 = outcomes[0], outcomes[1]
            price1 = o1.get("price")
            price2 = o2.get("price")

            if not odds_in_allowed_range(price1, cfg) or not odds_in_allowed_range(price2, cfg):
                continue

            p1 = american_to_prob(price1)
            p2 = american_to_prob(price2)
            if p1 is None or p2 is None:
                continue

            nv1, nv2 = remove_vig_two_way(p1, p2)

            pt1 = normalize_point(o1.get("point"))
            pt2 = normalize_point(o2.get("point"))

            k1 = _market_outcome_key(str(o1.get("name")), pt1, market_key)
            k2 = _market_outcome_key(str(o2.get("name")), pt2, market_key)

            grouped.setdefault(k1, []).append(nv1)
            grouped.setdefault(k2, []).append(nv2)

    return grouped


def build_market_fair_probs(
    bookmakers: List[dict],
    market_key: str,
    cfg: AppConfig,
) -> Dict[str, float]:
    grouped = _collect_no_vig_probs(bookmakers, market_key, cfg)
    fair_probs: Dict[str, float] = {}

    for key, probs in grouped.items():
        if len(probs) < cfg.min_books_required:
            continue

        base_prob = mean(probs)
        dispersion = max(probs) - min(probs) if len(probs) > 1 else 0.0

        bonus = min(dispersion * cfg.disagreement_bonus_weight, 0.0075)
        fair_probs[key] = round(base_prob + bonus, 6)

    return fair_probs


def build_market_disagreement_bonus(
    bookmakers: List[dict],
    market_key: str,
    cfg: AppConfig,
) -> Dict[str, float]:
    grouped = _collect_no_vig_probs(bookmakers, market_key, cfg)
    bonuses: Dict[str, float] = {}

    for key, probs in grouped.items():
        if len(probs) < cfg.min_books_required:
            continue

        dispersion = max(probs) - min(probs) if len(probs) > 1 else 0.0
        bonus_pct = min(dispersion * 100 * cfg.disagreement_bonus_weight, 0.75)
        bonuses[key] = round(bonus_pct, 2)

    return bonuses


def dedupe_best_lines(rows: List[dict]) -> List[dict]:
    grouped: Dict[str, List[dict]] = {}

    for row in rows:
        key = "|".join(
            [
                row["event_id"],
                row["market"],
                row["outcome_name"],
                str(row["point"]),
            ]
        )
        grouped.setdefault(key, []).append(row)

    best_rows: List[dict] = []
    for group_rows in grouped.values():
        best_row = max(group_rows, key=lambda r: r["odds"])
        best_rows.append(best_row)

    return best_rows


def keep_best_one_side_per_market(rows: List[dict]) -> List[dict]:
    grouped: Dict[str, List[dict]] = {}

    for row in rows:
        point_key = "NA" if row["point"] is None else str(row["point"])
        key = "|".join([row["event_id"], row["market"], point_key])
        grouped.setdefault(key, []).append(row)

    final_rows: List[dict] = []
    for group_rows in grouped.values():
        best_row = max(
            group_rows,
            key=lambda r: (
                r.get("signal_score", r["edge_pct"] if r["edge_pct"] is not None else -9999),
                r["edge_pct"] if r["edge_pct"] is not None else -9999,
            ),
        )
        final_rows.append(best_row)

    return final_rows


def build_best_line_rows_for_game(game: dict, sport: str, cfg: AppConfig) -> List[dict]:
    home_team = str(game.get("home_team"))
    away_team = str(game.get("away_team"))
    commence_time = game.get("commence_time")
    bookmakers = game.get("bookmakers", [])

    if not is_future_event(commence_time, cfg.min_minutes_ahead):
        return []

    event_id = build_event_id(sport, home_team, away_team, commence_time)
    snapshot_time = utc_now_iso()
    all_rows: List[dict] = []

    for market_key in ("h2h", "spreads", "totals"):
        fair_probs = build_market_fair_probs(bookmakers, market_key, cfg)
        disagreement_bonuses = build_market_disagreement_bonus(bookmakers, market_key, cfg)
        raw_rows: List[dict] = []

        for bookmaker in bookmakers:
            bookmaker_title = bookmaker.get("title", "Unknown")

            for market in bookmaker.get("markets", []):
                if market.get("key") != market_key:
                    continue

                for outcome in market.get("outcomes", []):
                    odds = outcome.get("price")
                    if not odds_in_allowed_range(odds, cfg):
                        continue

                    point = normalize_point(outcome.get("point"))
                    outcome_name = str(outcome.get("name"))
                    implied_prob = american_to_prob(odds)

                    fair_key = _market_outcome_key(outcome_name, point, market_key)
                    fair_prob = fair_probs.get(fair_key)
                    disagreement_bonus_pct = disagreement_bonuses.get(fair_key, 0.0)

                    if implied_prob is None or fair_prob is None:
                        continue

                    edge_pct = calculate_edge(
                        fair_prob,
                        implied_prob,
                        move_from_open=0,
                        disagreement_bonus=disagreement_bonus_pct,
                    )

                    signal_tier = classify_signal(edge_pct, cfg)

                    raw_rows.append(
                        {
                            "snapshot_time": snapshot_time,
                            "sport": sport,
                            "event_id": event_id,
                            "provider_event_id": game.get("id"),
                            "commence_time": commence_time,
                            "home_team": home_team,
                            "away_team": away_team,
                            "market": market_key,
                            "outcome_name": outcome_name,
                            "point": point,
                            "bookmaker": bookmaker_title,
                            "odds": int(odds),
                            "implied_prob": round(implied_prob, 6),
                            "consensus_prob": round(fair_prob, 6),
                            "edge_pct": round(edge_pct, 2),
                            "signal_tier": signal_tier,
                        }
                    )

        all_rows.extend(dedupe_best_lines(raw_rows))

    return all_rows


def score_signal_row(row: dict, cfg: AppConfig) -> float:
    edge = float(row.get("edge_pct") or 0.0)

    move_from_prev = row.get("move_from_prev")
    move_from_open = row.get("move_from_open")

    movement_bonus = 0.0

    if move_from_prev is not None:
        movement_bonus += abs(move_from_prev) * cfg.movement_bonus_weight * 0.01

    if move_from_open is not None:
        movement_bonus += abs(move_from_open) * cfg.movement_bonus_weight * 0.01

    return round(edge + movement_bonus, 4)


def rank_signal_rows(rows: List[dict], cfg: AppConfig) -> List[dict]:
    filtered = [r for r in rows if (r.get("edge_pct") or 0.0) >= cfg.min_edge_for_signal]

    for row in filtered:
        row["signal_score"] = score_signal_row(row, cfg)

    ranked = sorted(filtered, key=lambda r: r["signal_score"], reverse=True)

    for idx, row in enumerate(ranked, start=1):
        row["signal_rank"] = idx

    return ranked
