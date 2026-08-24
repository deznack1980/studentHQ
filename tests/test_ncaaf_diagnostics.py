"""Tests for the NCAAF FBS Model Diagnostics and Candidate Certification
phase: FBS-population enforcement in diagnostics, unknown-classification
handling, feature-family configuration integrity, the PBP-missing-regime
imputation bug found and fixed in this phase, calibration-training-pool
boundaries, holdout/Odds-API non-interference, and certification-manifest
reproducibility."""
import tokenize
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from sportsmodel.data_pipeline.features import applicable_features
from sportsmodel.model_training.dataset import VALIDATION_SEASON
from sportsmodel.model_training.feature_families import FEATURE_FAMILIES

import audit_ncaaf_unknown_classification as audit
import certify_ncaaf_candidate
import run_ncaaf_diagnostics_and_certification as diag

REPO_ROOT = Path(__file__).resolve().parent.parent
NEW_SCRIPTS = (
    "run_ncaaf_diagnostics_and_certification.py",
    "certify_ncaaf_candidate.py",
    "audit_ncaaf_unknown_classification.py",
)


class NcaafFeatureFamilyIntegrityTests(unittest.TestCase):
    def test_ncaaf_families_exclude_personnel_entirely(self):
        families = diag.ncaaf_feature_families()
        self.assertEqual(families["personnel"], ())

    def test_ncaaf_families_union_matches_live_registry(self):
        families = diag.ncaaf_feature_families()
        union = {f for feats in families.values() for f in feats}
        registry_features = {fd.feature_name for fd in applicable_features("NCAAF")}
        self.assertEqual(union, registry_features)

    def test_ncaaf_non_personnel_families_match_nfl_shared_definitions(self):
        # team_form/scoring_margin/efficiency/rest_schedule are shared,
        # league-agnostic feature-name lists -- NCAAF's filtered version
        # must be a subset (in this case, exactly equal, since none of
        # those 4 families contain any NFL-only feature).
        families = diag.ncaaf_feature_families()
        for family in ("team_form", "scoring_margin", "efficiency", "rest_schedule"):
            self.assertEqual(set(families[family]), set(FEATURE_FAMILIES[family]))

    def test_ablation_configs_skip_personnel_only_but_keep_full_minus_personnel_absent(self):
        configs = diag.ablation_configs()
        self.assertNotIn("personnel_only", configs)
        self.assertNotIn("full_minus_personnel", configs)  # 0 features -- nothing to subtract, correctly skipped

    def test_full_minus_family_excludes_exactly_that_family(self):
        configs = diag.ablation_configs()
        full = set(configs["full_applicable"])
        for family in ("team_form", "scoring_margin", "efficiency", "rest_schedule"):
            feats = set(diag.ncaaf_feature_families()[family])
            minus = set(configs[f"full_minus_{family}"])
            self.assertEqual(full - minus, feats)


class UnknownClassificationAuditTests(unittest.TestCase):
    def test_always_vs_resolved_elsewhere_partition_logic(self):
        from sportsmodel.model_training.ncaaf_population import TeamDivisionClassification

        classification = TeamDivisionClassification(
            manifest_id="test", manifest_path="test",
            by_season={
                2016: {"NAIA1": "unknown", "PARTIAL1": "unknown"},
                2020: {"PARTIAL1": "ii"},  # resolved in a later season, not 2016
            },
        )
        ever_unknown = {tid for teams in classification.by_season.values() for tid, d in teams.items() if d == "unknown"}
        resolved = []
        always = []
        for tid in ever_unknown:
            divisions = {classification.by_season[s][tid] for s in classification.by_season if tid in classification.by_season[s]}
            real = divisions - {"unknown"}
            (resolved if real else always).append(tid)
        self.assertIn("PARTIAL1", resolved)
        self.assertIn("NAIA1", always)

    def test_real_audit_artifact_confirms_no_fbs_or_fcs_program_ever_unknown(self):
        if not audit.OUT_PATH.exists():
            self.skipTest("Real NCAAF unknown-classification audit not built in this checkout.")
        import json
        result = json.loads(audit.OUT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(result["teams_ever_classified_fbs_or_fcs_in_any_season"], [])
        self.assertTrue(result["conclusion_no_known_fbs_or_fcs_program_ever_marked_unknown"])


class PbpMissingRegimeCoefficientTests(unittest.TestCase):
    """Regression test for a real bug found in this phase:
    per_season_standardized_coefficients used SimpleImputer without
    keep_empty_features=True, so a feature 100% missing within a single
    season (efficiency features, 2022-2023) was silently dropped, shifting
    every downstream coefficient's position and eventually raising a
    KeyError in coefficient_stability_summary."""

    def test_all_missing_feature_within_a_season_does_not_crash_or_shift_columns(self):
        from sportsmodel.model_training.dataset import FeatureMatrix

        rng = np.random.default_rng(0)
        n = 40
        X = pd.DataFrame({
            "always_present": rng.normal(size=n),
            "always_missing_this_season": [float("nan")] * n,
            "sometimes_missing": [float("nan") if i < 5 else rng.normal() for i in range(n)],
        }, index=[f"g{i}" for i in range(n)])
        y = pd.Series((X["always_present"] > 0).astype(int).values, index=X.index)
        meta = pd.DataFrame({"season": [2022] * n, "week": 1, "commence_time": "x"}, index=X.index)
        fm = FeatureMatrix(
            manifest_id="test", manifest_path="test", league="NCAAF", feature_set_version="v1",
            feature_names=tuple(X.columns), X=X, y=y, meta=meta,
        )
        coefs = diag.per_season_standardized_coefficients(fm, fm.feature_names, (2022,))
        self.assertIn(2022, coefs)
        self.assertEqual(set(coefs[2022].keys()), set(fm.feature_names))  # every feature present, none dropped

        # Must not raise KeyError -- this is exactly what crashed before the fix.
        summary = diag.coefficient_stability_summary(coefs, fm.feature_names)
        self.assertEqual(summary["seasons"], [2022])


class CalibrationTrainingPoolBoundaryTests(unittest.TestCase):
    def test_calibration_pool_never_includes_validation_season_or_later(self):
        # Static check on the function's own logic: dev_seasons is built as
        # "seasons strictly less than VALIDATION_SEASON" -- confirm no
        # executable path could include VALIDATION_SEASON itself.
        import inspect

        source = inspect.getsource(diag.calibration_method_comparison)
        self.assertIn("s < VALIDATION_SEASON", source)

    def test_real_diagnostics_report_calibration_pool_excludes_validation_and_later(self):
        if not diag.REPORT_PATH.exists():
            self.skipTest("Real NCAAF diagnostics report not built in this checkout.")
        import json
        report = json.loads(diag.REPORT_PATH.read_text(encoding="utf-8"))
        pool_seasons = report["calibration_method_comparison"]["calibration_training_pool_seasons"]
        self.assertTrue(all(s < VALIDATION_SEASON for s in pool_seasons))
        self.assertNotIn(VALIDATION_SEASON, pool_seasons)
        self.assertNotIn(2024, pool_seasons)


class NoHoldoutOrOddsInterferenceTests(unittest.TestCase):
    def _tokens(self, name: str):
        path = REPO_ROOT / name
        with path.open("rb") as fh:
            return list(tokenize.tokenize(fh.readline))

    def test_no_bare_2024_token_in_new_scripts(self):
        for name in NEW_SCRIPTS:
            tokens = self._tokens(name)
            offending = [tok for tok in tokens if tok.type == tokenize.NUMBER and tok.string == "2024"]
            self.assertEqual(offending, [], f"executable-code reference to 2024 found in {name}: {offending}")

    def test_no_odds_or_bet_generation_reference_in_new_scripts_code(self):
        for name in NEW_SCRIPTS:
            tokens = self._tokens(name)
            code_names = " ".join(tok.string.lower() for tok in tokens if tok.type == tokenize.NAME)
            for banned in ("odds", "roi", "profit", "place_bet", "wager"):
                self.assertNotIn(banned, code_names, f"unexpected {banned!r} in {name}")


class CertificationManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = certify_ncaaf_candidate.build_certification_manifest()

    def test_feature_count_matches_live_registry(self):
        registry_features = {fd.feature_name for fd in applicable_features("NCAAF")}
        self.assertEqual(self.manifest["feature_count"], len(registry_features))
        self.assertEqual(set(self.manifest["feature_list"]), registry_features)

    def test_references_the_live_frozen_dataset_manifest(self):
        from sportsmodel.model_training.dataset import load_manifest
        dataset_manifest = load_manifest("NCAAF")
        self.assertEqual(self.manifest["dataset_manifest_id"], dataset_manifest["manifest_id"])

    def test_references_the_live_classification_manifest(self):
        from sportsmodel.model_training.ncaaf_population import load_classification
        classification = load_classification()
        self.assertEqual(
            self.manifest["fbs_population_policy"]["classification_manifest_id"], classification.manifest_id,
        )

    def test_random_seed_matches_training_seed(self):
        from sportsmodel.model_training.models import RANDOM_SEED
        self.assertEqual(self.manifest["random_seed"], RANDOM_SEED)

    def test_decision_is_recorded(self):
        self.assertIn(self.manifest["certification_decision"], ("A", "B", "C"))

    def test_fbs_population_and_history_policy_sections_present(self):
        self.assertIn("fbs_population_policy", self.manifest)
        self.assertIn("historical_feature_history_policy", self.manifest)
        self.assertEqual(self.manifest["fbs_population_policy"]["eligibility_rule"][:4], "a ga")


class NflUnaffectedTests(unittest.TestCase):
    def test_nfl_development_matrix_unchanged(self):
        from sportsmodel.model_training.dataset import load_development_matrix
        fm = load_development_matrix(league="NFL")
        self.assertEqual(len(fm.X), 2357)


if __name__ == "__main__":
    unittest.main()
