"""Leakage, split-boundary, reproducibility, manifest-integrity, and
holdout-protection tests for the NFL walk-forward training pipeline
(Phase: Football Model Training & Walk-Forward Validation). Required before
any final-holdout (2024) evaluation may run."""
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.model_training.dataset import (
    FINAL_HOLDOUT_SEASON,
    HoldoutProtectionError,
    ManifestIntegrityError,
    build_feature_matrix,
    load_development_matrix,
    verify_manifest_integrity,
)
from sportsmodel.model_training.models import RANDOM_SEED, FullLogisticRegression
from sportsmodel.model_training.walk_forward import WALK_FORWARD_ORIGINS, _season_slice, run_walk_forward

REPO_ROOT = Path(__file__).resolve().parent.parent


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
    """seasons_and_games: {season: [(game_id, week, home, away, home_score, away_score)]}.
    Every game gets two real registry features (games_played_prior, is_home)
    on both sides so the diff matrix is well-formed; every other registry
    feature is intentionally left absent (must surface as NaN, not 0)."""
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


class ManifestIntegrityTests(unittest.TestCase):
    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        self.row_count = _build_fixture_db(self.db_file, {
            2016: [("g1", 1, "A", "B", 20, 10), ("g2", 2, "B", "A", 10, 20)],
        })
        with closing(sqlite3.connect(self.db_file)) as conn:
            self.schema_version = conn.execute("SELECT MAX(version) FROM normalization_migrations").fetchone()[0]

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_matching_manifest_does_not_raise(self):
        manifest = _fixture_manifest(self.row_count, self.schema_version)
        verify_manifest_integrity(self.db_file, "NFL", manifest)  # must not raise

    def test_wrong_row_count_raises(self):
        manifest = _fixture_manifest(self.row_count + 100, self.schema_version)
        with self.assertRaises(ManifestIntegrityError):
            verify_manifest_integrity(self.db_file, "NFL", manifest)

    def test_wrong_schema_version_raises(self):
        manifest = _fixture_manifest(self.row_count, self.schema_version + 1)
        with self.assertRaises(ManifestIntegrityError):
            verify_manifest_integrity(self.db_file, "NFL", manifest)


class HoldoutProtectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        _build_fixture_db(self.db_file, {
            2016: [("g1", 1, "A", "B", 20, 10)],
            FINAL_HOLDOUT_SEASON: [("g2", 1, "A", "B", 20, 10)],
        })

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_requesting_2024_alone_raises(self):
        with self.assertRaises(HoldoutProtectionError):
            load_development_matrix(self.db_file, league="NFL", seasons=(FINAL_HOLDOUT_SEASON,))

    def test_requesting_2024_mixed_with_other_seasons_raises(self):
        with self.assertRaises(HoldoutProtectionError):
            load_development_matrix(self.db_file, league="NFL", seasons=(2016, FINAL_HOLDOUT_SEASON))

    def test_default_seasons_never_include_2024(self):
        # Default call would hit manifest verification against the real
        # frozen manifest (not this fixture db), so just check the constant
        # directly -- the real end-to-end default path is covered by
        # train_football_walk_forward.py's own successful run.
        from sportsmodel.model_training.dataset import DEVELOPMENT_SEASONS, RESERVED_SEASON
        self.assertNotIn(FINAL_HOLDOUT_SEASON, DEVELOPMENT_SEASONS + (RESERVED_SEASON,))

    def test_no_bare_2024_reference_in_training_modules(self):
        # Static guard: 2024 may appear in comments/docstrings (explaining
        # the safeguard is fine and desirable) but never as an executable
        # code token in the walk-forward loop or the CLI script -- so a
        # future edit can't accidentally wire the holdout season into a
        # normal run. Uses tokenize to distinguish code from prose.
        import tokenize

        for path in (
            REPO_ROOT / "SportsModel" / "model_training" / "walk_forward.py",
            REPO_ROOT / "train_football_walk_forward.py",
        ):
            with path.open("rb") as fh:
                tokens = list(tokenize.tokenize(fh.readline))
            offending = [
                tok for tok in tokens
                if tok.type == tokenize.NUMBER and tok.string == "2024"
            ]
            self.assertEqual(
                offending, [],
                f"executable-code reference to 2024 found in {path}: {offending}",
            )


class SplitBoundaryTests(unittest.TestCase):
    def test_origins_are_expanding_windows_starting_2016(self):
        for train_seasons, eval_season in WALK_FORWARD_ORIGINS:
            self.assertEqual(train_seasons[0], 2016)
            self.assertEqual(train_seasons, tuple(range(2016, eval_season)))

    def test_eval_seasons_are_2019_through_2023_no_gaps_no_duplicates(self):
        eval_seasons = [eval_season for _, eval_season in WALK_FORWARD_ORIGINS]
        self.assertEqual(eval_seasons, [2019, 2020, 2021, 2022, 2023])

    def test_final_holdout_season_never_appears_as_an_origin_or_eval_target(self):
        for train_seasons, eval_season in WALK_FORWARD_ORIGINS:
            self.assertNotIn(FINAL_HOLDOUT_SEASON, train_seasons)
            self.assertNotEqual(eval_season, FINAL_HOLDOUT_SEASON)


class LeakageTests(unittest.TestCase):
    def test_every_origins_train_seasons_strictly_precede_its_eval_season(self):
        for train_seasons, eval_season in WALK_FORWARD_ORIGINS:
            self.assertLess(max(train_seasons), eval_season)

    def test_season_slice_never_mixes_train_and_eval_rows(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        _build_fixture_db(db_file, {
            2016: [("g1", 1, "A", "B", 20, 10), ("g2", 2, "B", "A", 10, 20)],
            2017: [("g3", 1, "A", "C", 15, 12)],
        })
        manifest = _fixture_manifest(6, 5)
        fm = build_feature_matrix(db_file, league="NFL", seasons=(2016, 2017), manifest=manifest)
        X_train, y_train = _season_slice(fm, (2016,))
        X_eval, y_eval = _season_slice(fm, 2017)
        self.assertEqual(set(X_train.index) & set(X_eval.index), set())
        self.assertEqual(len(X_train), 2)
        self.assertEqual(len(X_eval), 1)
        self._tmp_ctx.cleanup()

    def test_missing_features_are_nan_not_fabricated_zero(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        _build_fixture_db(db_file, {2016: [("g1", 1, "A", "B", 20, 10)]})
        manifest = _fixture_manifest(4, 5)
        fm = build_feature_matrix(db_file, league="NFL", seasons=(2016,), manifest=manifest)
        # rolling_win_rate_5 was never inserted for this fixture game -- must
        # surface as NaN, never as a fabricated 0.0.
        self.assertTrue(fm.X["rolling_win_rate_5"].isna().all())
        self._tmp_ctx.cleanup()


class ReproducibilityTests(unittest.TestCase):
    def test_same_seed_and_data_produce_identical_predictions(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        # Alternate which side wins (i % 3 == 0 -> away outscores home) so y
        # has both classes -- logistic regression can't fit on one class.
        games = [
            (f"g{i}", i % 4 + 1, "A" if i % 2 == 0 else "B", "B" if i % 2 == 0 else "A",
             (10 if i % 3 == 0 else 24), (24 if i % 3 == 0 else 10))
            for i in range(20)
        ]
        _build_fixture_db(db_file, {2016: games})
        manifest = _fixture_manifest(80, 5)
        fm = build_feature_matrix(db_file, league="NFL", seasons=(2016,), manifest=manifest)

        model_a = FullLogisticRegression()
        model_a.fit(fm.X, fm.y)
        model_b = FullLogisticRegression()
        model_b.fit(fm.X, fm.y)

        self.assertEqual(RANDOM_SEED, 42)
        pred_a = model_a.predict_proba(fm.X)
        pred_b = model_b.predict_proba(fm.X)
        self.assertTrue((pred_a == pred_b).all(), "identical seed/data must yield identical predictions")
        self._tmp_ctx.cleanup()


class ExperimentFamilySmokeTest(unittest.TestCase):
    """Confirms run_walk_forward doesn't silently drop origins for a
    non-trivial fixture and that every result stays within a valid
    probability range -- a cheap sanity net, not a numerical-accuracy test
    (that's what tests/test_football_features_v1.py already covers for the
    underlying feature computation)."""

    def test_walk_forward_runs_all_origins_with_enough_history(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        seasons = {}
        for season in range(2016, 2020):
            seasons[season] = [
                (f"g{season}_{i}", i + 1, "A" if i % 2 == 0 else "B", "B" if i % 2 == 0 else "A",
                 (10 if i % 3 == 0 else 24), (24 if i % 3 == 0 else 10))
                for i in range(6)
            ]
        _build_fixture_db(db_file, seasons)
        manifest = _fixture_manifest(6 * 4 * 4, 5)
        fm = build_feature_matrix(db_file, league="NFL", seasons=tuple(seasons), manifest=manifest)

        origins = (((2016, 2017, 2018), 2019),)
        results = run_walk_forward(lambda: FullLogisticRegression(), fm, origins=origins)
        self.assertEqual(len(results), 1)
        probs_ok = results[0].metrics.log_loss > 0 and 0 <= results[0].metrics.accuracy <= 1
        self.assertTrue(probs_ok)
        self._tmp_ctx.cleanup()


if __name__ == "__main__":
    unittest.main()
