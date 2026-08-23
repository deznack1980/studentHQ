"""SportsModel Football Feature Set v1. See docs/football_feature_catalog.md."""

from .registry import FEATURE_REGISTRY, FEATURE_SET_VERSION, applicable_features, get_feature_definition
from .v1 import ComputedFeature, compute_features_for_team

__all__ = [
    "FEATURE_REGISTRY", "FEATURE_SET_VERSION", "applicable_features", "get_feature_definition",
    "ComputedFeature", "compute_features_for_team",
]
