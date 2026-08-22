from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping


MODEL_NAME = "sportsmodel-football"
MODEL_VERSION = "football-baseline-v1"
FEATURE_VERSION = "football-core-v1"


@dataclass(frozen=True)
class FootballFeatures:
    team_rating_diff: float
    recent_form_diff: float = 0.0
    offense_diff: float = 0.0
    defense_diff: float = 0.0
    rest_diff: float = 0.0
    home_field: float = 0.0


@dataclass(frozen=True)
class FootballPrediction:
    probability: float
    confidence: float
    feature_score: float
    rationale: str


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, x))))


def predict(features: FootballFeatures) -> FootballPrediction:
    """Independent baseline probability model. No sportsbook odds are model inputs.

    Coefficients are deliberately provisional until trained/calibrated on historical
    NFL/NCAAF datasets. This function establishes the leakage-safe model contract.
    """
    score = (
        0.55 * features.team_rating_diff
        + 0.15 * features.recent_form_diff
        + 0.12 * features.offense_diff
        - 0.12 * features.defense_diff
        + 0.03 * features.rest_diff
        + 0.08 * features.home_field
    )
    probability = _sigmoid(score)
    confidence = min(1.0, abs(probability - 0.5) * 2.0)
    rationale = (
        f"rating={features.team_rating_diff:.3f}; form={features.recent_form_diff:.3f}; "
        f"offense={features.offense_diff:.3f}; defense={features.defense_diff:.3f}; "
        f"rest={features.rest_diff:.3f}; home={features.home_field:.3f}"
    )
    return FootballPrediction(probability, confidence, score, rationale)


def from_mapping(values: Mapping[str, float]) -> FootballPrediction:
    return predict(FootballFeatures(**{k: float(values.get(k, 0.0)) for k in FootballFeatures.__dataclass_fields__}))
