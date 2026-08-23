"""Regression test for a real bug found while starting the NCAAF
model-development pipeline: `games.season_type` uses a different native
vocabulary per league (each raw source's own token, passed through
normalization unmapped) -- NFL uses "REG" (nflverse), NCAAF uses "regular"
(cfbfastR). `SportsModel/model_training/dataset.py` used to hardcode the
literal "REG" in its regular-season filter, which silently returned zero
rows for NCAAF (load_development_matrix(league="NCAAF") returned an empty
matrix, no error). Fixed with a `REGULAR_SEASON_TYPE` league->token mapping.
"""
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.model_training.dataset import REGULAR_SEASON_TYPE, build_feature_matrix


def _insert_game(conn, game_id, league, season, season_type, commence_time, home, away, home_score, away_score, week=1):
    conn.execute(
        """
        INSERT INTO games (game_id, league_id, season, week, season_type, commence_time,
            home_team_id, away_team_id, home_score, away_score, is_final, raw_source_file_id, normalized_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'fixture', ?)
        """,
        (game_id, league, season, week, season_type, commence_time, home, away, home_score, away_score, commence_time),
    )


def _insert_feature(conn, league, game_id, team_id, feature_name, value, value_type):
    conn.execute(
        """
        INSERT INTO feature_store (feature_row_id, feature_set_version, league_id, target_game_id,
            target_team_id, opponent_team_id, data_cutoff_at, generated_at, feature_name, feature_value,
            feature_value_type, source_entity, source_record_ref, source_known_at, eligibility_class,
            transformation_name, transformation_version)
        VALUES (?, ?, ?, ?, ?, 'opp', '2016-01-01T00:00:00Z', '2016-01-01T00:00:00Z', ?, ?, ?,
            'games', NULL, '2016-01-01T00:00:00Z', 'historical', 'test', 'v1')
        """,
        (str(uuid.uuid4()), FEATURE_SET_VERSION, league, game_id, team_id, feature_name,
         None if value is None else str(value), value_type),
    )


def _build_fixture_db(db_file: str, league: str, regular_type: str, other_type: str) -> int:
    """One regular-season game (should be found) and one non-regular-season
    game tagged with that league's own postseason-ish token (should be
    excluded), mirroring the real per-league vocabularies."""
    apply_normalization_schema(db_file)
    row_count = 0
    with closing(sqlite3.connect(db_file)) as conn, conn:
        _insert_game(conn, "reg1", league, 2016, regular_type, "2016-09-01T18:00:00+00:00", "A", "B", 20, 10)
        _insert_game(conn, "post1", league, 2016, other_type, "2016-12-01T18:00:00+00:00", "A", "B", 7, 21)
        for game_id in ("reg1", "post1"):
            for team_id in ("A", "B"):
                _insert_feature(conn, league, game_id, team_id, "games_played_prior", 0, "int")
                _insert_feature(conn, league, game_id, team_id, "is_home", "True", "bool")
                row_count += 2
    return row_count


def _fixture_manifest(row_count: int, schema_version: int) -> dict:
    return {
        "manifest_id": "fixture-manifest", "_path": "fixture", "row_count": row_count,
        "feature_set_version": FEATURE_SET_VERSION, "canonical_schema_version": schema_version,
    }


class RegularSeasonTypeMappingTests(unittest.TestCase):
    def _run_for_league(self, league: str, regular_type: str, other_type: str):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = str(Path(tmp) / "norm.db")
            row_count = _build_fixture_db(db_file, league, regular_type, other_type)
            with closing(sqlite3.connect(db_file)) as conn:
                schema_version = conn.execute("SELECT MAX(version) FROM normalization_migrations").fetchone()[0]
            manifest = _fixture_manifest(row_count, schema_version)
            fm = build_feature_matrix(db_file, league=league, seasons=(2016,), manifest=manifest)
            return fm

    def test_registry_covers_both_leagues(self):
        self.assertEqual(REGULAR_SEASON_TYPE["NFL"], "REG")
        self.assertEqual(REGULAR_SEASON_TYPE["NCAAF"], "regular")

    def test_ncaaf_regular_season_game_is_found_not_silently_empty(self):
        fm = self._run_for_league("NCAAF", "regular", "postseason")
        self.assertEqual(len(fm.X), 1)  # only the regular-season game, the postseason one excluded
        self.assertIn("reg1", fm.X.index)
        self.assertNotIn("post1", fm.X.index)

    def test_nfl_regular_season_game_is_found_unchanged(self):
        fm = self._run_for_league("NFL", "REG", "WC")
        self.assertEqual(len(fm.X), 1)
        self.assertIn("reg1", fm.X.index)
        self.assertNotIn("post1", fm.X.index)

    def test_ncaaf_game_mistakenly_tagged_with_nfls_token_is_excluded(self):
        """Proves the mapping is actually being used (not just coincidentally
        matching) -- an NCAAF game tagged "REG" (the NFL token, not NCAAF's
        real "regular") must NOT be treated as a regular-season game."""
        fm = self._run_for_league("NCAAF", "REG", "postseason")
        self.assertEqual(len(fm.X), 0)


if __name__ == "__main__":
    unittest.main()
