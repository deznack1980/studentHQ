"""Tests for the NFL Model Diagnostics and Candidate Certification phase:
feature-family integrity, the ablation model, calibration-error math,
coefficient-stability math, and holdout protection for the new diagnostics
script (Priority 7 of that phase)."""
import tokenize
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from sportsmodel.data_pipeline.features import applicable_features
from sportsmodel.model_training.feature_families import (
    FEATURE_FAMILIES,
    all_family_features,
    family_of,
)
from sportsmodel.model_training.metrics import expected_calibration_error
from sportsmodel.model_training.models import RANDOM_SEED, FeatureSubsetLogisticRegression

import certify_nfl_candidate
import run_nfl_diagnostics_and_certification as diag

REPO_ROOT = Path(__file__).resolve().parent.parent


class FeatureFamilyIntegrityTests(unittest.TestCase):
    def test_families_are_pairwise_disjoint(self):
        seen = set()
        for family, features in FEATURE_FAMILIES.items():
            overlap = seen & set(features)
            self.assertEqual(overlap, set(), f"{family} overlaps previously-seen features: {overlap}")
            seen |= set(features)

    def test_union_of_families_matches_live_nfl_registry_exactly(self):
        registry_features = {fd.feature_name for fd in applicable_features("NFL")}
        self.assertEqual(set(all_family_features()), registry_features)

    def test_no_duplicate_features_within_or_across_families(self):
        features = all_family_features()
        self.assertEqual(len(features), len(set(features)))

    def test_family_of_raises_for_unknown_feature(self):
        with self.assertRaises(KeyError):
            family_of("not_a_real_feature")

    def test_family_of_matches_declared_membership(self):
        for family, features in FEATURE_FAMILIES.items():
            for feature in features:
                self.assertEqual(family_of(feature), family)


class AblationConfigTests(unittest.TestCase):
    def test_full_minus_family_excludes_exactly_that_family(self):
        configs = diag.ablation_configs()
        full = set(configs["full_30feat"])
        for family, features in FEATURE_FAMILIES.items():
            minus = set(configs[f"full_minus_{family}"])
            self.assertEqual(full - minus, set(features))
            self.assertEqual(minus | set(features), full)

    def test_family_only_configs_match_family_membership(self):
        configs = diag.ablation_configs()
        for family, features in FEATURE_FAMILIES.items():
            self.assertEqual(set(configs[f"{family}_only"]), set(features))

    def test_core_baseline_is_the_four_hand_picked_features(self):
        from sportsmodel.model_training.models import SIMPLE_HEURISTIC_FEATURES
        configs = diag.ablation_configs()
        self.assertEqual(set(configs["core_baseline_4feat"]), set(SIMPLE_HEURISTIC_FEATURES))


class FeatureSubsetLogisticRegressionTests(unittest.TestCase):
    def _toy_frame(self, n=40, seed=0):
        rng = np.random.default_rng(seed)
        X = pd.DataFrame({
            "used_a": rng.normal(size=n),
            "used_b": rng.normal(size=n),
            "unused": rng.normal(size=n) * 1000,  # would dominate if accidentally included
        })
        y = pd.Series((X["used_a"] + X["used_b"] > 0).astype(int))
        return X, y

    def test_predictions_are_unaffected_by_columns_outside_the_subset(self):
        X, y = self._toy_frame()
        model_a = FeatureSubsetLogisticRegression(features=("used_a", "used_b"))
        model_a.fit(X, y)
        pred_a = model_a.predict_proba(X)

        X_perturbed = X.copy()
        X_perturbed["unused"] = X_perturbed["unused"] * -1  # flip the excluded column
        model_b = FeatureSubsetLogisticRegression(features=("used_a", "used_b"))
        model_b.fit(X_perturbed, y)
        pred_b = model_b.predict_proba(X_perturbed)

        np.testing.assert_allclose(pred_a, pred_b)

    def test_reproducible_with_fixed_seed(self):
        X, y = self._toy_frame()
        m1 = FeatureSubsetLogisticRegression(features=("used_a", "used_b")).fit(X, y)
        m2 = FeatureSubsetLogisticRegression(features=("used_a", "used_b")).fit(X, y)
        self.assertEqual(RANDOM_SEED, 42)
        np.testing.assert_array_equal(m1.predict_proba(X), m2.predict_proba(X))

    def test_config_records_the_feature_list(self):
        model = FeatureSubsetLogisticRegression(features=("used_a", "used_b"))
        self.assertEqual(model.config["features"], ["used_a", "used_b"])


class ExpectedCalibrationErrorTests(unittest.TestCase):
    def test_perfect_calibration_is_zero(self):
        table = [{"mean_predicted": 0.3, "observed_rate": 0.3, "n": 50}, {"mean_predicted": 0.7, "observed_rate": 0.7, "n": 50}]
        self.assertEqual(expected_calibration_error(table), 0.0)

    def test_known_miscalibration_matches_hand_computed_value(self):
        table = [{"mean_predicted": 0.2, "observed_rate": 0.5, "n": 10}, {"mean_predicted": 0.8, "observed_rate": 0.8, "n": 90}]
        # weighted mean abs gap = (10*0.3 + 90*0.0) / 100 = 0.03
        self.assertAlmostEqual(expected_calibration_error(table), 0.03, places=6)

    def test_empty_table_is_zero_not_a_division_error(self):
        self.assertEqual(expected_calibration_error([]), 0.0)


class CoefficientStabilitySummaryTests(unittest.TestCase):
    def test_identical_coefficients_every_season_have_correlation_one_and_no_sign_flips(self):
        coefs = {2019: {"f1": 1.0, "f2": -2.0}, 2020: {"f1": 1.0, "f2": -2.0}, 2021: {"f1": 1.0, "f2": -2.0}}
        summary = diag.coefficient_stability_summary(coefs, ("f1", "f2"))
        self.assertEqual(summary["sign_flip_features"], [])
        self.assertAlmostEqual(summary["mean_pairwise_correlation"], 1.0, places=6)

    def test_sign_flip_is_detected(self):
        coefs = {2019: {"f1": 1.0, "f2": 2.0}, 2020: {"f1": -1.0, "f2": 2.0}, 2021: {"f1": 1.0, "f2": 2.0}}
        summary = diag.coefficient_stability_summary(coefs, ("f1", "f2"))
        self.assertIn("f1", summary["sign_flip_features"])
        self.assertNotIn("f2", summary["sign_flip_features"])

    def test_single_season_returns_no_pairwise_data(self):
        summary = diag.coefficient_stability_summary({2019: {"f1": 1.0}}, ("f1",))
        self.assertIsNone(summary["mean_pairwise_correlation"])
        self.assertEqual(summary["pairwise_correlation"], {})


class ScheduleDiagnosticsHoldoutProtectionTests(unittest.TestCase):
    def test_including_2024_raises(self):
        from sportsmodel.model_training.dataset import FINAL_HOLDOUT_SEASON, HoldoutProtectionError
        with self.assertRaises(HoldoutProtectionError):
            diag.schedule_diagnostics("unused.db", "NFL", (2023, FINAL_HOLDOUT_SEASON))


class NoBareHoldoutReferenceTests(unittest.TestCase):
    """Static guard mirroring tests/test_football_model_training.py's check:
    2024 may appear in docstrings/comments but never as an executable-code
    token anywhere in this phase's new diagnostics/certification scripts."""

    def _assert_no_2024_token(self, path: Path):
        with path.open("rb") as fh:
            tokens = list(tokenize.tokenize(fh.readline))
        offending = [tok for tok in tokens if tok.type == tokenize.NUMBER and tok.string == "2024"]
        self.assertEqual(offending, [], f"executable-code reference to 2024 found in {path}: {offending}")

    def test_no_bare_2024_token_in_diagnostics_script(self):
        self._assert_no_2024_token(REPO_ROOT / "run_nfl_diagnostics_and_certification.py")

    def test_no_bare_2024_token_in_certification_script(self):
        self._assert_no_2024_token(REPO_ROOT / "certify_nfl_candidate.py")


class CertificationManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = certify_nfl_candidate.build_certification_manifest()

    def test_feature_count_is_30_and_matches_registry(self):
        registry_features = {fd.feature_name for fd in applicable_features("NFL")}
        self.assertEqual(self.manifest["feature_count"], 30)
        self.assertEqual(set(self.manifest["feature_list"]), registry_features)

    def test_references_the_live_frozen_dataset_manifest(self):
        from sportsmodel.model_training.dataset import load_manifest
        dataset_manifest = load_manifest("NFL")
        self.assertEqual(self.manifest["dataset_manifest_id"], dataset_manifest["manifest_id"])

    def test_random_seed_matches_training_seed(self):
        self.assertEqual(self.manifest["random_seed"], RANDOM_SEED)

    def test_decision_is_recorded(self):
        self.assertIn(self.manifest["certification_decision"], ("A", "B", "C"))


if __name__ == "__main__":
    unittest.main()
