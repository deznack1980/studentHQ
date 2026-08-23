"""Chronological walk-forward evaluation over the development window
(2016-2023). Every origin trains on strictly-earlier seasons than the one
it evaluates -- no random shuffling across time, per
docs/football_chronological_split_design.md."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from .dataset import FeatureMatrix, VALIDATION_SEASON
from .metrics import EvalMetrics, evaluate
from .models import WalkForwardModel

# (train_seasons, eval_season) -- matches docs/football_chronological_split_design.md.
# 2023 is the last origin's eval season = the validation season used for
# model/configuration selection. 2024 never appears here (dataset.py would
# refuse to load it anyway).
WALK_FORWARD_ORIGINS: tuple[tuple[tuple[int, ...], int], ...] = tuple(
    (tuple(range(2016, eval_season)), eval_season) for eval_season in range(2019, VALIDATION_SEASON + 1)
)


@dataclass(frozen=True)
class OriginResult:
    train_seasons: tuple[int, ...]
    eval_season: int
    metrics: EvalMetrics


def _season_slice(fm: FeatureMatrix, seasons: tuple[int, ...] | int) -> tuple[pd.DataFrame, pd.Series]:
    if isinstance(seasons, int):
        mask = fm.meta["season"] == seasons
    else:
        mask = fm.meta["season"].isin(seasons)
    game_ids = fm.meta.index[mask]
    return fm.X.loc[game_ids], fm.y.loc[game_ids]


def run_walk_forward(
    model_factory: Callable[[], WalkForwardModel], fm: FeatureMatrix,
    origins: tuple[tuple[tuple[int, ...], int], ...] = WALK_FORWARD_ORIGINS,
) -> list[OriginResult]:
    results = []
    for train_seasons, eval_season in origins:
        X_train, y_train = _season_slice(fm, train_seasons)
        X_eval, y_eval = _season_slice(fm, eval_season)
        if X_train.empty or X_eval.empty:
            continue
        model = model_factory()
        model.fit(X_train, y_train)
        y_prob = model.predict_proba(X_eval)
        results.append(OriginResult(train_seasons=train_seasons, eval_season=eval_season, metrics=evaluate(y_eval, y_prob)))
    return results


def aggregate_metrics(results: list[OriginResult]) -> dict:
    """Simple pooled aggregate across all origins -- mean of each metric,
    weighted by eval-window size for log_loss/brier/accuracy, plus a
    straight mean for roc_auc (undefined-per-origin cases excluded)."""
    if not results:
        return {}
    total_n = sum(r.metrics.n for r in results)
    weighted = lambda attr: sum(getattr(r.metrics, attr) * r.metrics.n for r in results) / total_n
    aucs = [r.metrics.roc_auc for r in results if r.metrics.roc_auc is not None]
    return {
        "n": total_n,
        "log_loss": round(weighted("log_loss"), 4),
        "brier_score": round(weighted("brier_score"), 4),
        "accuracy": round(weighted("accuracy"), 4),
        "roc_auc": round(float(np.mean(aucs)), 4) if aucs else None,
        "origins": len(results),
    }
