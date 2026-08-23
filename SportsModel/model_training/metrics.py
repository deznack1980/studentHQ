"""Probability-quality and discrimination metrics for the walk-forward
harness. Deliberately excludes any ROI/profit/betting metric -- this phase
evaluates probability quality, not historical betting performance."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.calibration import calibration_curve
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, roc_auc_score


@dataclass(frozen=True)
class EvalMetrics:
    n: int
    log_loss: float
    brier_score: float
    roc_auc: float | None  # None if eval window has only one class present
    accuracy: float
    calibration_table: list[dict]  # per-bin: mean_predicted, observed_rate, n

    def to_dict(self) -> dict:
        return {
            "n": self.n, "log_loss": self.log_loss, "brier_score": self.brier_score,
            "roc_auc": self.roc_auc, "accuracy": self.accuracy,
            "calibration_table": self.calibration_table,
        }


def _calibration_table(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> list[dict]:
    n_bins = min(n_bins, max(1, len(np.unique(y_prob)) // 2 or 1))
    try:
        observed, predicted = calibration_curve(y_true, y_prob, n_bins=n_bins, strategy="quantile")
    except ValueError:
        observed, predicted = calibration_curve(y_true, y_prob, n_bins=min(3, n_bins), strategy="uniform")
    bin_edges = np.quantile(y_prob, np.linspace(0, 1, len(predicted) + 1))
    counts = []
    for lo, hi in zip(bin_edges[:-1], bin_edges[1:]):
        mask = (y_prob >= lo) & (y_prob <= hi)
        counts.append(int(mask.sum()))
    return [
        {"mean_predicted": round(float(p), 4), "observed_rate": round(float(o), 4), "n": c}
        for p, o, c in zip(predicted, observed, counts)
    ]


def expected_calibration_error(calibration_table: list[dict]) -> float:
    """Sample-weighted mean absolute gap between predicted and observed rate
    across the calibration table's bins -- the standard ECE definition."""
    total_n = sum(bin_["n"] for bin_ in calibration_table)
    if total_n == 0:
        return 0.0
    weighted_gap = sum(
        bin_["n"] * abs(bin_["mean_predicted"] - bin_["observed_rate"]) for bin_ in calibration_table
    )
    return weighted_gap / total_n


def evaluate(y_true, y_prob) -> EvalMetrics:
    y_true = np.asarray(y_true, dtype=float)
    y_prob = np.clip(np.asarray(y_prob, dtype=float), 1e-6, 1 - 1e-6)

    roc_auc = None
    if len(np.unique(y_true)) > 1:
        roc_auc = float(roc_auc_score(y_true, y_prob))

    return EvalMetrics(
        n=len(y_true),
        log_loss=float(log_loss(y_true, y_prob, labels=[0, 1])),
        brier_score=float(brier_score_loss(y_true, y_prob)),
        roc_auc=roc_auc,
        accuracy=float(accuracy_score(y_true, (y_prob >= 0.5).astype(int))),
        calibration_table=_calibration_table(y_true, y_prob),
    )
