"""Tests for the NCAAF FBS-modeling-scope population-correction phase:
season-aware division classification, the FBS-vs-FBS eligibility policy,
point-in-time safety across division transitions, and NFL/Odds-API/holdout
non-interference."""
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
from sportsmodel.model_training.dataset import build_feature_matrix, load_development_matrix
from sportsmodel.model_training.ncaaf_population import (
    ELIGIBLE,
    EXCLUDED_FBS_VS_FCS,
    EXCLUDED_FCS_VS_FCS,
    EXCLUDED_NON_FBS,
    EXCLUDED_OTHER,
    EXCLUDED_UNKNOWN,
    ClassificationLoadError,
    TeamDivisionClassification,
    classify_game_eligibility,
    filter_to_fbs_universe,
    load_classification,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ALL_DIVISIONS = ("fbs", "fcs", "ii", "iii", "unknown")


class TeamDivisionClassificationTests(unittest.TestCase):
    def setUp(self):
        self.classification = TeamDivisionClassification(
            manifest_id="test", manifest_path="test",
            by_season={2016: {"T1": "fcs"}, 2017: {"T1": "fbs", "T2": "conflict"}},
        )

    def test_returns_correct_division_for_known_season(self):
        self.assertEqual(self.classification.division_of(2016, "T1"), "fcs")
        self.assertEqual(self.classification.division_of(2017, "T1"), "fbs")

    def test_unknown_team_is_unknown(self):
        self.assertEqual(self.classification.division_of(2016, "NOT_A_TEAM"), "unknown")

    def test_missing_season_entirely_is_unknown(self):
        self.assertEqual(self.classification.division_of(1999, "T1"), "unknown")

    def test_conflict_is_treated_as_unknown_not_guessed(self):
        self.assertEqual(self.classification.division_of(2017, "T2"), "unknown")

    def test_load_classification_raises_for_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ClassificationLoadError):
                load_classification(Path(tmp) / "does_not_exist.json")

    def test_load_classification_round_trips_a_written_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "classification.json"
            path.write_text(json.dumps({
                "manifest_id": str(uuid.uuid4()),
                "classification_by_season": {"2020": {"X": "fbs"}},
            }), encoding="utf-8")
            loaded = load_classification(path)
            self.assertEqual(loaded.division_of(2020, "X"), "fbs")


class EligibilityPolicyPartitionTests(unittest.TestCase):
    """The eligibility function must be exhaustive (never raise, never
    return anything outside its declared reason set) and correctly enforce
    the FBS-vs-FBS-only preferred policy."""

    def setUp(self):
        self.classification = TeamDivisionClassification(
            manifest_id="test", manifest_path="test",
            by_season={2020: {"FBS1": "fbs", "FBS2": "fbs", "FCS1": "fcs", "FCS2": "fcs", "II1": "ii", "III1": "iii"}},
        )

    def test_fbs_vs_fbs_is_eligible(self):
        self.assertEqual(classify_game_eligibility(2020, "FBS1", "FBS2", self.classification), ELIGIBLE)

    def test_fbs_vs_fcs_excluded_either_order(self):
        self.assertEqual(classify_game_eligibility(2020, "FBS1", "FCS1", self.classification), EXCLUDED_FBS_VS_FCS)
        self.assertEqual(classify_game_eligibility(2020, "FCS1", "FBS1", self.classification), EXCLUDED_FBS_VS_FCS)

    def test_fcs_vs_fcs_excluded(self):
        self.assertEqual(classify_game_eligibility(2020, "FCS1", "FCS2", self.classification), EXCLUDED_FCS_VS_FCS)

    def test_neither_side_fbs_and_not_fcs_vs_fcs_is_non_fbs(self):
        self.assertEqual(classify_game_eligibility(2020, "II1", "III1", self.classification), EXCLUDED_NON_FBS)
        self.assertEqual(classify_game_eligibility(2020, "FCS1", "II1", self.classification), EXCLUDED_NON_FBS)

    def test_fbs_vs_lower_division_other_than_fcs_is_other(self):
        self.assertEqual(classify_game_eligibility(2020, "FBS1", "II1", self.classification), EXCLUDED_OTHER)
        self.assertEqual(classify_game_eligibility(2020, "III1", "FBS1", self.classification), EXCLUDED_OTHER)

    def test_unknown_on_either_side_excludes_even_if_other_side_is_fbs(self):
        self.assertEqual(classify_game_eligibility(2020, "FBS1", "GHOST", self.classification), EXCLUDED_UNKNOWN)
        self.assertEqual(classify_game_eligibility(2020, "GHOST", "FBS1", self.classification), EXCLUDED_UNKNOWN)

    def test_exhaustive_over_every_division_pair(self):
        valid = {ELIGIBLE, EXCLUDED_FBS_VS_FCS, EXCLUDED_FCS_VS_FCS, EXCLUDED_NON_FBS, EXCLUDED_UNKNOWN, EXCLUDED_OTHER}
        teams_by_division = {"fbs": "FBS1", "fcs": "FCS1", "ii": "II1", "iii": "III1", "unknown": "GHOST"}
        for home_div in ALL_DIVISIONS:
            for away_div in ALL_DIVISIONS:
                verdict = classify_game_eligibility(2020, teams_by_division[home_div], teams_by_division[away_div], self.classification)
                self.assertIn(verdict, valid)


class PointInTimeSafetyTests(unittest.TestCase):
    """Season-aware classification: a team's division must come only from
    its own season's record, never from another season (a division
    transition must produce different verdicts for different seasons)."""

    def test_fixture_transition_gives_different_verdicts_by_season(self):
        classification = TeamDivisionClassification(
            manifest_id="test", manifest_path="test",
            by_season={
                2016: {"RISER": "fcs", "OPP": "fbs"},
                2017: {"RISER": "fbs", "OPP": "fbs"},
            },
        )
        self.assertEqual(classify_game_eligibility(2016, "RISER", "OPP", classification), EXCLUDED_FBS_VS_FCS)
        self.assertEqual(classify_game_eligibility(2017, "RISER", "OPP", classification), ELIGIBLE)

    def test_real_data_transition_team_324_fcs_then_fbs(self):
        """NCAAF-324 is a real team found (during this phase's investigation)
        to be classified FCS in 2016 and FBS every season 2017-2025 in the
        actual built classification manifest -- an end-to-end, real-data
        confirmation that classification is season-scoped, not "current
        membership applied retroactively"."""
        manifest_path = REPO_ROOT / "data" / "manifests" / "ncaaf_team_division_by_season.json"
        if not manifest_path.exists():
            self.skipTest("ncaaf_team_division_by_season.json not built in this checkout.")
        classification = load_classification(manifest_path)
        self.assertEqual(classification.division_of(2016, "NCAAF-324"), "fcs")
        self.assertEqual(classification.division_of(2017, "NCAAF-324"), "fbs")
        self.assertEqual(classification.division_of(2023, "NCAAF-324"), "fbs")


class FilterToFbsUniverseTests(unittest.TestCase):
    def _insert_game(self, conn, game_id, season, home, away, hs, as_, week=1):
        commence = f"{season}-09-{week:02d}T18:00:00+00:00"
        conn.execute(
            """
            INSERT INTO games (game_id, league_id, season, week, season_type, commence_time,
                home_team_id, away_team_id, home_score, away_score, is_final, raw_source_file_id, normalized_at)
            VALUES (?, 'NCAAF', ?, ?, 'regular', ?, ?, ?, ?, ?, 1, 'fixture', ?)
            """,
            (game_id, season, week, commence, home, away, hs, as_, commence),
        )

    def _insert_feature(self, conn, game_id, team_id):
        conn.execute(
            """
            INSERT INTO feature_store (feature_row_id, feature_set_version, league_id, target_game_id,
                target_team_id, opponent_team_id, data_cutoff_at, generated_at, feature_name, feature_value,
                feature_value_type, source_entity, source_record_ref, source_known_at, eligibility_class,
                transformation_name, transformation_version)
            VALUES (?, ?, 'NCAAF', ?, ?, 'opp', '2016-01-01T00:00:00Z', '2016-01-01T00:00:00Z', 'games_played_prior', '0', 'int',
                'games', NULL, '2016-01-01T00:00:00Z', 'historical', 'test', 'v1')
            """,
            (str(uuid.uuid4()), FEATURE_SET_VERSION, game_id, team_id),
        )

    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        apply_normalization_schema(self.db_file)
        games = [
            ("g_fbs_fbs", "FBS1", "FBS2", 20, 10),
            ("g_fbs_fcs", "FBS1", "FCS1", 40, 3),
            ("g_fcs_fcs", "FCS1", "FCS2", 14, 7),
            ("g_fbs_ii", "FBS1", "II1", 50, 0),
        ]
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            for i, (gid, home, away, hs, as_) in enumerate(games):
                self._insert_game(conn, gid, 2020, home, away, hs, as_, week=i + 1)
                self._insert_feature(conn, gid, home)
                self._insert_feature(conn, gid, away)
        self.manifest = {
            "manifest_id": "fixture", "_path": "fixture", "row_count": 8,
            "feature_set_version": FEATURE_SET_VERSION, "canonical_schema_version": 5,
        }
        self.classification = TeamDivisionClassification(
            manifest_id="test", manifest_path="test",
            by_season={2020: {"FBS1": "fbs", "FBS2": "fbs", "FCS1": "fcs", "FCS2": "fcs", "II1": "ii"}},
        )

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_only_fbs_vs_fbs_game_survives(self):
        with closing(sqlite3.connect(self.db_file)) as conn:
            schema_version = conn.execute("SELECT MAX(version) FROM normalization_migrations").fetchone()[0]
        manifest = {**self.manifest, "canonical_schema_version": schema_version}
        fm = build_feature_matrix(self.db_file, league="NCAAF", seasons=(2020,), manifest=manifest)
        filtered, report = filter_to_fbs_universe(fm, self.db_file, self.classification)

        self.assertEqual(list(filtered.X.index), ["g_fbs_fbs"])
        self.assertEqual(report["total_input_games"], 4)
        self.assertEqual(report["eligible_games"], 1)
        self.assertEqual(report["excluded_games"], 3)
        self.assertEqual(report["excluded_by_reason"][EXCLUDED_FBS_VS_FCS], 1)
        self.assertEqual(report["excluded_by_reason"][EXCLUDED_FCS_VS_FCS], 1)
        self.assertEqual(report["excluded_by_reason"][EXCLUDED_OTHER], 1)


class NoHoldoutOrOddsInterferenceTests(unittest.TestCase):
    def test_ncaaf_population_module_never_uses_allow_holdout(self):
        source = (REPO_ROOT / "SportsModel" / "model_training" / "ncaaf_population.py").read_text(encoding="utf-8")
        self.assertNotIn("allow_holdout=True", source)

    def test_ncaaf_population_module_has_no_odds_reference(self):
        source = (REPO_ROOT / "SportsModel" / "model_training" / "ncaaf_population.py").read_text(encoding="utf-8").lower()
        self.assertNotIn("odds", source)

    def test_classification_builder_has_no_odds_reference(self):
        source = (REPO_ROOT / "build_ncaaf_team_classification.py").read_text(encoding="utf-8").lower()
        self.assertNotIn("odds", source)


class NewScriptsSafetyTests(unittest.TestCase):
    """Static checks (mirroring tests/test_football_model_training.py's
    tokenize-based pattern) for the two new Task 6/7 scripts: no executable
    reference to the final holdout season, and no Odds API dependency."""

    SCRIPTS = ("train_ncaaf_fbs_walk_forward.py", "analyze_ncaaf_historical_feature_policy.py")

    def test_no_bare_2024_token_in_new_scripts(self):
        for name in self.SCRIPTS:
            path = REPO_ROOT / name
            with path.open("rb") as fh:
                tokens = list(tokenize.tokenize(fh.readline))
            offending = [tok for tok in tokens if tok.type == tokenize.NUMBER and tok.string == "2024"]
            self.assertEqual(offending, [], f"executable-code reference to 2024 found in {name}: {offending}")

    def _code_names(self, name: str) -> str:
        path = REPO_ROOT / name
        with path.open("rb") as fh:
            tokens = list(tokenize.tokenize(fh.readline))
        return " ".join(tok.string.lower() for tok in tokens if tok.type == tokenize.NAME)

    def test_no_odds_reference_in_new_scripts_code(self):
        for name in self.SCRIPTS:
            self.assertNotIn("odds", self._code_names(name))

    def test_no_bet_generation_reference_in_new_scripts_code(self):
        for name in self.SCRIPTS:
            code_names = self._code_names(name)
            for banned in ("roi", "profit", "place_bet", "wager"):
                self.assertNotIn(banned, code_names, f"unexpected {banned!r} in {name}")


class NflUnaffectedTests(unittest.TestCase):
    def test_nfl_development_matrix_unchanged_by_ncaaf_work(self):
        fm = load_development_matrix(league="NFL")
        self.assertEqual(len(fm.X), 2357)
        self.assertEqual(fm.manifest_id, "2e717c88-1398-4736-8ea4-7e462f30f935")


if __name__ == "__main__":
    unittest.main()
