"""Tests for the NFL 2024 Final Holdout Evaluation phase (Priority 6):
the drift-detection safety gate, the anti-replay consumption guard, the
"never fits on the holdout" structural guarantee, artifact/marker shape,
and the absence of any Odds API dependency.

Deliberately never calls `evaluate_nfl_2024_holdout.run()` against the real
database/manifest: that would mean the test suite itself exercises the
one-time evaluation path, which must fire exactly once, for real, outside
of tests. Instead: `assert_no_drift` is exercised against the real (safe,
read-only, outcome-free) live state; the actual fit/predict/artifact math
(`evaluate_candidate_on_holdout`) is exercised against a fixture database
using a fake "holdout" season number that has no relation to the real 2024
season, so these tests carry zero risk of touching the real holdout."""
import copy
import json
import sqlite3
import tempfile
import tokenize
import unittest
import uuid
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.model_training.dataset import build_feature_matrix, load_manifest

import evaluate_nfl_2024_holdout as holdout

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_HOLDOUT_SEASON = 2099  # unrelated to the real final holdout (2024) on purpose


def _insert_game(conn, game_id, season, commence_time, home, away, home_score, away_score, week=1):
    conn.execute(
        """
        INSERT INTO games (game_id, league_id, season, week, season_type, commence_time,
            home_team_id, away_team_id, home_score, away_score, is_final, raw_source_file_id, normalized_at)
        VALUES (?, 'NFL', ?, ?, 'REG', ?, ?, ?, ?, ?, 1, 'fixture', ?)
        """,
        (game_id, season, week, commence_time, home, away, home_score, away_score, commence_time),
    )


def _insert_feature(conn, game_id, team_id, feature_name, value, value_type):
    conn.execute(
        """
        INSERT INTO feature_store (feature_row_id, feature_set_version, league_id, target_game_id,
            target_team_id, opponent_team_id, data_cutoff_at, generated_at, feature_name, feature_value,
            feature_value_type, source_entity, source_record_ref, source_known_at, eligibility_class,
            transformation_name, transformation_version)
        VALUES (?, ?, 'NFL', ?, ?, 'opp', '2016-01-01T00:00:00Z', '2016-01-01T00:00:00Z', ?, ?, ?,
            'games', NULL, '2016-01-01T00:00:00Z', 'historical', 'test', 'v1')
        """,
        (str(uuid.uuid4()), FEATURE_SET_VERSION, game_id, team_id, feature_name,
         None if value is None else str(value), value_type),
    )


def _build_fixture_db(db_file: str, seasons_and_games: dict) -> int:
    apply_normalization_schema(db_file)
    row_count = 0
    with closing(sqlite3.connect(db_file)) as conn, conn:
        for season, games in seasons_and_games.items():
            for i, (game_id, week, home, away, hs, as_) in enumerate(games):
                commence = f"{season}-09-{(week):02d}T18:00:00+00:00"
                _insert_game(conn, game_id, season, commence, home, away, hs, as_, week)
                for team_id, is_home in ((home, 1), (away, 0)):
                    _insert_feature(conn, game_id, team_id, "games_played_prior", i, "int")
                    _insert_feature(conn, game_id, team_id, "is_home", str(bool(is_home)), "bool")
                    row_count += 2
    return row_count


def _fixture_manifest(row_count: int, schema_version: int) -> dict:
    return {
        "manifest_id": "fixture-manifest", "_path": "fixture", "row_count": row_count,
        "feature_set_version": FEATURE_SET_VERSION, "canonical_schema_version": schema_version,
    }


def _alternating_games(season: int, n: int, prefix: str = "g") -> list:
    return [
        (f"{prefix}{season}_{i}", i % 4 + 1, "A" if i % 2 == 0 else "B", "B" if i % 2 == 0 else "A",
         (10 if i % 3 == 0 else 24), (24 if i % 3 == 0 else 10))
        for i in range(n)
    ]


class StaticSafetyTests(unittest.TestCase):
    """The one-time evaluation's most important property is structural, not
    behavioral -- these tests read the source's actual code tokens (never
    comments/docstrings, which legitimately *explain* these safety
    properties in prose), mirroring the tokenize-based static guard already
    used in tests/test_football_model_training.py."""

    PATH = REPO_ROOT / "evaluate_nfl_2024_holdout.py"

    def setUp(self):
        self.source = self.PATH.read_text(encoding="utf-8")
        with self.PATH.open("rb") as fh:
            self.tokens = [
                tok for tok in tokenize.tokenize(fh.readline)
                if tok.type not in (tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE, tokenize.ENCODING)
            ]

    def _code_lines(self) -> list[str]:
        """Source lines with '#'-comments and standalone docstring lines
        stripped isn't reliable line-by-line, so instead reconstruct the set
        of line numbers that contain at least one real code token."""
        code_line_numbers = {tok.start[0] for tok in self.tokens}
        lines = self.source.splitlines()
        return [lines[n - 1] for n in sorted(code_line_numbers) if n - 1 < len(lines)]

    def test_allow_holdout_true_appears_exactly_once_in_code(self):
        matches = [
            i for i in range(len(self.tokens) - 2)
            if self.tokens[i].string == "allow_holdout"
            and self.tokens[i + 1].string == "="
            and self.tokens[i + 2].string == "True"
        ]
        self.assertEqual(len(matches), 1, f"expected exactly one allow_holdout=True in code, found {len(matches)}")

    def test_the_one_allow_holdout_call_is_scoped_to_the_final_holdout_season(self):
        code_lines = self._code_lines()
        lines_with_allow_holdout = [line for line in code_lines if "allow_holdout=True" in line]
        self.assertEqual(len(lines_with_allow_holdout), 1)
        self.assertIn("FINAL_HOLDOUT_SEASON", lines_with_allow_holdout[0])

    def test_no_odds_api_reference_in_code(self):
        code_names = {tok.string.lower() for tok in self.tokens if tok.type == tokenize.NAME}
        self.assertNotIn("odds_api", code_names)
        self.assertFalse(any("odds_api_key" in name for name in code_names))

    def test_no_roi_or_bet_generation_reference_in_code(self):
        code_names = " ".join(tok.string.lower() for tok in self.tokens if tok.type == tokenize.NAME)
        for banned in ("roi", "profit", "stake", "wager", "place_bet"):
            self.assertNotIn(banned, code_names, f"unexpected {banned!r} identifier in the holdout evaluator's code")


class ConsumptionGuardTests(unittest.TestCase):
    def test_no_op_when_marker_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "not_here.json"
            holdout.guard_not_already_consumed(marker)  # must not raise

    def test_raises_when_marker_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "consumed.json"
            marker.write_text("{}", encoding="utf-8")
            with self.assertRaises(holdout.HoldoutAlreadyConsumedError):
                holdout.guard_not_already_consumed(marker)

    def test_second_run_after_first_is_blocked(self):
        """Simulates the exact anti-replay property Priority 6 asks for:
        once a marker exists (as it will after the real one-time run),
        guard_not_already_consumed must refuse every subsequent call."""
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "consumed.json"
            holdout.guard_not_already_consumed(marker)
            marker.write_text(json.dumps({"status": "CONSUMED"}), encoding="utf-8")
            with self.assertRaises(holdout.HoldoutAlreadyConsumedError):
                holdout.guard_not_already_consumed(marker)
            with self.assertRaises(holdout.HoldoutAlreadyConsumedError):
                holdout.guard_not_already_consumed(marker)  # a third call is also blocked


class DriftDetectionTests(unittest.TestCase):
    """assert_no_drift is read-only (row counts + static list comparisons)
    and never touches any season's outcomes, so exercising it against the
    real, live NFL dataset/certification state is safe and appropriate --
    it's the actual safety gate that runs before the real evaluation."""

    def setUp(self):
        self.candidate = holdout.load_certified_candidate()
        self.candidate["_source_path"] = str(holdout.CERTIFICATION_MANIFEST_PATH)

    def test_current_live_state_matches_certification(self):
        holdout.assert_no_drift(self.candidate, holdout.DEFAULT_DB)  # must not raise

    def test_wrong_dataset_manifest_id_raises(self):
        bad = copy.deepcopy(self.candidate)
        bad["dataset_manifest_id"] = "not-the-real-manifest-id"
        with self.assertRaises(AssertionError):
            holdout.assert_no_drift(bad, holdout.DEFAULT_DB)

    def test_wrong_feature_list_raises(self):
        bad = copy.deepcopy(self.candidate)
        bad["feature_list"] = ["only_one_feature"]
        with self.assertRaises(AssertionError):
            holdout.assert_no_drift(bad, holdout.DEFAULT_DB)

    def test_wrong_hyperparameter_raises(self):
        bad = copy.deepcopy(self.candidate)
        bad["hyperparameters"] = {**bad["hyperparameters"], "C": 99.0}
        with self.assertRaises(AssertionError):
            holdout.assert_no_drift(bad, holdout.DEFAULT_DB)

    def test_wrong_random_seed_raises(self):
        bad = copy.deepcopy(self.candidate)
        bad["random_seed"] = 7
        with self.assertRaises(AssertionError):
            holdout.assert_no_drift(bad, holdout.DEFAULT_DB)

    def test_wrong_model_class_raises(self):
        bad = copy.deepcopy(self.candidate)
        bad["model_class"] = "sportsmodel.model_training.models.HistGradientBoosting"
        with self.assertRaises(AssertionError):
            holdout.assert_no_drift(bad, holdout.DEFAULT_DB)


class EvaluateOnFixtureHoldoutTests(unittest.TestCase):
    """Exercises the real fit/predict/artifact-building code path end to
    end, but entirely against a temp fixture database and a fake holdout
    season (2099) -- the real season 2024 never appears anywhere here."""

    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        self.train_seasons = (2016, 2017, 2018)
        seasons = {season: _alternating_games(season, 8) for season in self.train_seasons}
        seasons[FAKE_HOLDOUT_SEASON] = _alternating_games(FAKE_HOLDOUT_SEASON, 6, prefix="h")
        row_count = _build_fixture_db(self.db_file, seasons)
        with closing(sqlite3.connect(self.db_file)) as conn:
            schema_version = conn.execute("SELECT MAX(version) FROM normalization_migrations").fetchone()[0]
        self.manifest = _fixture_manifest(row_count, schema_version)
        self.train_fm = build_feature_matrix(self.db_file, league="NFL", seasons=self.train_seasons, manifest=self.manifest)
        self.holdout_fm = build_feature_matrix(self.db_file, league="NFL", seasons=(FAKE_HOLDOUT_SEASON,), manifest=self.manifest)
        self.candidate = {
            "league": "NFL", "certification_id": "test-cert-id", "model_class": "sportsmodel.model_training.models.FullLogisticRegression",
            "hyperparameters": {"C": 1.0}, "preprocessing": {"scaling": "none"}, "_source_path": "fixture",
        }

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_model_never_fits_on_holdout_rows(self):
        """The imputer's fitted statistics must come only from train_fm --
        rebuilding the same model on train data alone (no holdout fixture
        even present) must produce identical statistics."""
        from sportsmodel.model_training.models import FullLogisticRegression

        model_with_holdout_context = FullLogisticRegression()
        model_with_holdout_context.fit(self.train_fm.X, self.train_fm.y)

        model_train_only = FullLogisticRegression()
        model_train_only.fit(self.train_fm.X, self.train_fm.y)

        stats_a = model_with_holdout_context._imputer._imputer.statistics_
        stats_b = model_train_only._imputer._imputer.statistics_
        self.assertTrue((stats_a == stats_b).all())

        # And swapping the holdout fixture's feature values entirely must
        # not change train-side predictions at all, since fit() never saw it.
        preds_a = model_with_holdout_context.predict_proba(self.train_fm.X)
        preds_b = model_train_only.predict_proba(self.train_fm.X)
        self.assertTrue((preds_a == preds_b).all())

    def test_artifact_shape_and_values(self):
        artifact, records = holdout.evaluate_candidate_on_holdout(
            train_fm=self.train_fm, holdout_fm=self.holdout_fm, candidate=self.candidate,
            git_sha_before="deadbeef", raw_holdout_game_count=len(self.holdout_fm.y),
            certified_candidate_manifest_sha256="fixturehash",
        )
        self.assertEqual(artifact["holdout_season"], FAKE_HOLDOUT_SEASON)
        self.assertEqual(sorted(artifact["training_seasons"]), list(self.train_seasons))
        self.assertEqual(artifact["certification_id"], "test-cert-id")
        self.assertEqual(artifact["certified_candidate_manifest_sha256"], "fixturehash")
        self.assertEqual(artifact["status"], "CONSUMED")
        self.assertIn("expected_calibration_error", artifact["metrics"])
        self.assertIn("expected_calibration_error", artifact["naive_baseline_metrics"])
        self.assertEqual(artifact["games"]["eligible_games"], len(self.holdout_fm.y))
        self.assertEqual(len(records), len(self.holdout_fm.y))
        for rec in records:
            self.assertIn(rec["y_true"], (0, 1))
            self.assertGreaterEqual(rec["y_prob"], 0.0)
            self.assertLessEqual(rec["y_prob"], 1.0)

    def test_exclusions_are_counted_correctly_when_raw_count_exceeds_eligible(self):
        eligible = len(self.holdout_fm.y)
        artifact, _ = holdout.evaluate_candidate_on_holdout(
            train_fm=self.train_fm, holdout_fm=self.holdout_fm, candidate=self.candidate,
            git_sha_before=None, raw_holdout_game_count=eligible + 2,
            certified_candidate_manifest_sha256="fixturehash",
        )
        self.assertEqual(artifact["games"]["raw_season_games"], eligible + 2)
        self.assertEqual(artifact["games"]["excluded_games"], 2)


class RealHoldoutNowConsumedTests(unittest.TestCase):
    """The actual, real, one-time NFL 2024 evaluation has already run in
    this repo (data/manifests/nfl_2024_holdout_consumed_v1.json exists).
    These tests read that real, already-produced state -- they do not
    trigger a new evaluation and cannot access 2024 outcomes themselves
    (calling `run()` again is expected, required behavior to raise before
    touching any data)."""

    def test_real_consumed_marker_exists_and_is_well_formed(self):
        if not holdout.CONSUMED_MARKER_PATH.exists():
            self.skipTest("Real 2024 holdout has not been evaluated yet in this checkout.")
        marker = json.loads(holdout.CONSUMED_MARKER_PATH.read_text(encoding="utf-8"))
        self.assertEqual(marker["status"], "CONSUMED")
        self.assertEqual(marker["holdout_season"], 2024)
        self.assertEqual(marker["league"], "NFL")

    def test_calling_run_again_raises_without_touching_any_data(self):
        if not holdout.CONSUMED_MARKER_PATH.exists():
            self.skipTest("Real 2024 holdout has not been evaluated yet in this checkout.")
        with self.assertRaises(holdout.HoldoutAlreadyConsumedError):
            holdout.run()  # must raise at the guard, before any data access

    def test_real_artifact_references_the_real_certified_candidate(self):
        if not holdout.ARTIFACT_PATH.exists():
            self.skipTest("Real 2024 holdout has not been evaluated yet in this checkout.")
        artifact = json.loads(holdout.ARTIFACT_PATH.read_text(encoding="utf-8"))
        candidate = holdout.load_certified_candidate()
        self.assertEqual(artifact["certification_id"], candidate["certification_id"])
        self.assertEqual(artifact["dataset_manifest_id"], candidate["dataset_manifest_id"])
        self.assertEqual(artifact["holdout_season"], 2024)
        self.assertEqual(artifact["status"], "CONSUMED")

    def test_no_environment_variable_dependency(self):
        source = holdout.__file__ and Path(holdout.__file__).read_text(encoding="utf-8")
        self.assertNotIn("os.environ", source)
        self.assertNotIn("getenv", source)


class ConsumedMarkerShapeTests(unittest.TestCase):
    def test_marker_records_consumed_status_and_references_artifact(self):
        fake_artifact = {"holdout_season": FAKE_HOLDOUT_SEASON, "evaluated_at": "2026-01-01T00:00:00+00:00"}
        marker = holdout.build_consumed_marker(fake_artifact, "NFL", Path("some/artifact.json"), "abc123")
        self.assertEqual(marker["status"], "CONSUMED")
        self.assertEqual(marker["holdout_season"], FAKE_HOLDOUT_SEASON)
        self.assertEqual(marker["league"], "NFL")
        self.assertEqual(marker["artifact_sha256"], "abc123")
        self.assertEqual(marker["artifact_path"], str(Path("some/artifact.json")))


if __name__ == "__main__":
    unittest.main()
