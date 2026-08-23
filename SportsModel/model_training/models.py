"""The small, controlled model family compared in the NFL walk-forward
pass. Every model shares one interface (fit / predict_proba) so
walk_forward.py is model-agnostic. No hyperparameter search -- one fixed
configuration per model, recorded in `config` for the experiment log."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression

RANDOM_SEED = 42

SIMPLE_HEURISTIC_FEATURES = (
    "rolling_win_rate_5", "rest_days", "rolling_point_diff_5", "strength_of_schedule_proxy",
)


class WalkForwardModel(Protocol):
    name: str
    config: dict

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "WalkForwardModel": ...
    def predict_proba(self, X: pd.DataFrame) -> np.ndarray: ...


class _ImputeWithIndicators:
    """Median-impute (fit on the training fold only) + one 0/1 missingness
    indicator column per feature that had any missingness in that training
    fold. Never fills with 0 -- median is the explicit, documented choice,
    and the indicator preserves "this was missing" as its own signal."""

    def __init__(self) -> None:
        # keep_empty_features=True: a feature that is 100% missing in a
        # given training fold (e.g. a sparse walk-forward origin) would
        # otherwise be silently dropped by SimpleImputer, shifting every
        # downstream column position/count and breaking the fixed
        # X.columns assumption. Kept as an explicit 0.0 fallback -- masked
        # for the model by that feature's own __was_missing indicator,
        # which is 1.0 for every row in that case.
        self._imputer = SimpleImputer(strategy="median", keep_empty_features=True)
        self._indicator_cols: list[str] = []

    def fit_transform(self, X: pd.DataFrame) -> pd.DataFrame:
        self._indicator_cols = [c for c in X.columns if X[c].isna().any()]
        imputed = pd.DataFrame(self._imputer.fit_transform(X), columns=X.columns, index=X.index)
        for col in self._indicator_cols:
            imputed[f"{col}__was_missing"] = X[col].isna().astype(float).values
        return imputed

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        imputed = pd.DataFrame(self._imputer.transform(X), columns=X.columns, index=X.index)
        for col in self._indicator_cols:
            imputed[f"{col}__was_missing"] = X[col].isna().astype(float).values
        return imputed


@dataclass
class NaiveBaseRate:
    """Floor baseline: predicts the training window's home-win rate for
    every game, ignoring all features."""
    name: str = "naive_base_rate"
    config: dict = field(default_factory=dict)
    _rate: float = field(init=False, default=0.5)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "NaiveBaseRate":
        self._rate = float(y.mean())
        self.config = {"home_win_rate": round(self._rate, 4)}
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return np.full(len(X), self._rate)


@dataclass
class SimpleHeuristicLR:
    """One step up from naive: logistic regression on 4 hand-picked,
    interpretable features. The bar a "full" model must clear to justify
    its extra complexity."""
    name: str = "simple_heuristic_lr"
    config: dict = field(default_factory=lambda: {"C": 1.0, "features": list(SIMPLE_HEURISTIC_FEATURES)})
    _model: LogisticRegression | None = field(init=False, default=None)
    _imputer: _ImputeWithIndicators | None = field(init=False, default=None)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "SimpleHeuristicLR":
        Xs = X[list(SIMPLE_HEURISTIC_FEATURES)]
        self._imputer = _ImputeWithIndicators()
        Xt = self._imputer.fit_transform(Xs)
        self._model = LogisticRegression(C=self.config["C"], max_iter=1000, random_state=RANDOM_SEED)
        self._model.fit(Xt, y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        Xs = X[list(SIMPLE_HEURISTIC_FEATURES)]
        Xt = self._imputer.transform(Xs)
        return self._model.predict_proba(Xt)[:, 1]


@dataclass
class FullLogisticRegression:
    """L2-regularized logistic regression on the full 30-feature diffed
    set, median-imputed with missingness indicators."""
    name: str = "full_logistic_regression"
    config: dict = field(default_factory=lambda: {"C": 1.0, "penalty": "l2"})
    _model: LogisticRegression | None = field(init=False, default=None)
    _imputer: _ImputeWithIndicators | None = field(init=False, default=None)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "FullLogisticRegression":
        self._imputer = _ImputeWithIndicators()
        Xt = self._imputer.fit_transform(X)
        # penalty="l2" is sklearn's default -- not passed explicitly to avoid
        # a FutureWarning (sklearn 1.8+ deprecates the `penalty` kwarg in
        # favor of l1_ratio/C), but recorded in self.config for the log.
        self._model = LogisticRegression(C=self.config["C"], max_iter=2000, random_state=RANDOM_SEED)
        self._model.fit(Xt, y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        Xt = self._imputer.transform(X)
        return self._model.predict_proba(Xt)[:, 1]


@dataclass
class FeatureSubsetLogisticRegression:
    """Logistic regression restricted to an explicit, named feature subset --
    same imputation policy as FullLogisticRegression. Used only for the
    controlled feature-family ablation family (Priority 3 of the NFL
    diagnostics phase): core/simple, one-family-only, and full-minus-one-
    family configurations, never for unrestricted feature search."""
    features: tuple[str, ...]
    name: str = "feature_subset_lr"
    config: dict = field(default_factory=dict)
    _model: LogisticRegression | None = field(init=False, default=None)
    _imputer: _ImputeWithIndicators | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        if not self.config:
            self.config = {"C": 1.0, "features": list(self.features)}

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "FeatureSubsetLogisticRegression":
        Xs = X[list(self.features)]
        self._imputer = _ImputeWithIndicators()
        Xt = self._imputer.fit_transform(Xs)
        self._model = LogisticRegression(C=self.config["C"], max_iter=2000, random_state=RANDOM_SEED)
        self._model.fit(Xt, y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        Xs = X[list(self.features)]
        Xt = self._imputer.transform(Xs)
        return self._model.predict_proba(Xt)[:, 1]


@dataclass
class HistGradientBoosting:
    """The one nonlinear candidate. Native NaN handling -- no imputation,
    no fabricated zeros, no missingness indicators needed (the algorithm
    routes missing values as their own split direction)."""
    name: str = "hist_gradient_boosting"
    config: dict = field(default_factory=lambda: {"max_iter": 150, "max_depth": 4, "learning_rate": 0.06})
    _model: HistGradientBoostingClassifier | None = field(init=False, default=None)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "HistGradientBoosting":
        self._model = HistGradientBoostingClassifier(
            max_iter=self.config["max_iter"], max_depth=self.config["max_depth"],
            learning_rate=self.config["learning_rate"], random_state=RANDOM_SEED,
        )
        self._model.fit(X, y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self._model.predict_proba(X)[:, 1]


@dataclass
class CalibratedHistGradientBoosting:
    """HistGradientBoosting wrapped in sigmoid (Platt) calibration, fit
    with internal cv=3 folds *within the training window only* -- this
    never touches the evaluation season, so it doesn't violate the
    no-random-shuffling-across-time rule (that rule governs the
    train/eval split, not internal cross-fitting on already-historical
    training data)."""
    name: str = "calibrated_hist_gradient_boosting"
    config: dict = field(default_factory=lambda: {
        "max_iter": 150, "max_depth": 4, "learning_rate": 0.06, "calibration_method": "sigmoid", "cv": 3,
    })
    _model: CalibratedClassifierCV | None = field(init=False, default=None)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "CalibratedHistGradientBoosting":
        base = HistGradientBoostingClassifier(
            max_iter=self.config["max_iter"], max_depth=self.config["max_depth"],
            learning_rate=self.config["learning_rate"], random_state=RANDOM_SEED,
        )
        self._model = CalibratedClassifierCV(base, method=self.config["calibration_method"], cv=self.config["cv"])
        self._model.fit(X, y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self._model.predict_proba(X)[:, 1]


def model_family() -> list[WalkForwardModel]:
    """The full, fixed, small model family for this phase -- in the order
    they should be reported (simplest first)."""
    return [
        NaiveBaseRate(), SimpleHeuristicLR(), FullLogisticRegression(),
        HistGradientBoosting(), CalibratedHistGradientBoosting(),
    ]
