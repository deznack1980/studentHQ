from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DatasetSpec:
    league: str
    target: str
    required_fields: tuple[str, ...]
    time_fields: tuple[str, ...]


FOOTBALL_DATASETS = {
    "NFL": DatasetSpec(
        league="NFL",
        target="home_win",
        required_fields=(
            "event_id", "season", "week", "commence_time", "home_team", "away_team",
            "home_score", "away_score", "is_final",
        ),
        time_fields=("commence_time", "source_published_at", "observed_at", "retrieved_at"),
    ),
    "NCAAF": DatasetSpec(
        league="NCAAF",
        target="home_win",
        required_fields=(
            "event_id", "season", "week", "commence_time", "home_team", "away_team",
            "home_score", "away_score", "is_final",
        ),
        time_fields=("commence_time", "source_published_at", "observed_at", "retrieved_at"),
    ),
}


LEAKAGE_RULES = (
    "Every feature row must carry data_cutoff_at.",
    "A source observation is eligible only when observed_at <= data_cutoff_at.",
    "Final scores, postgame stats, and future ratings must never enter pregame features.",
    "Sportsbook odds are evaluation/market-comparison inputs, not football model features.",
    "Train/validation/test splits are chronological, never random across future seasons.",
)


def describe() -> str:
    leagues = ", ".join(FOOTBALL_DATASETS)
    return f"Football training manifest ready: {leagues}; leakage rules={len(LEAKAGE_RULES)}"
