"""Regression tests for the 2016-2025 bounded historical target window
(docs/TRAINING_READINESS_10Y.md): target/training rows must never include a
season before 2016 or the 2026 forward/out-of-sample season, even though
those seasons' games legitimately exist in the normalized `games` table (as
lookback history or as un-trained forward data)."""
import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.normalize import nfl
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.data_pipeline.provenance import Provenance, write_provenance_sidecar

from generate_football_features import TARGET_SEASON_MAX, TARGET_SEASON_MIN, _target_games


def _write_raw_with_provenance(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    write_provenance_sidecar(path, Provenance(
        source="test-fixture", source_url="https://example.invalid/fixture",
        dataset_id="test", league="NFL", dataset_type="schedules_results", file_name=path.name,
        retrieved_at="2026-01-01T00:00:00+00:00", observed_at="2026-01-01T00:00:00+00:00",
        source_published_at=None, season=None, trust_status="trusted",
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    ))
    return path


class TargetSeasonWindowTests(unittest.TestCase):
    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_ctx.name)
        self.db_file = str(self.tmp_path / "norm.db")
        apply_normalization_schema(self.db_file)

        games_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2015_01_BUF_KC,2015,REG,1,2015-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"   # pre-window: lookback only
            "2016_01_BUF_KC,2016,REG,1,2016-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"   # window start
            "2025_04_KC_LAC,2025,REG,4,2025-09-28,Sunday,13:00,KC,27,LAC,24,Home\n"   # window end
            "2026_01_KC_BAL,2026,REG,1,2026-09-05,Sunday,13:00,KC,27,BAL,20,Home\n"   # forward/out-of-sample
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "games.csv", games_csv)
        nfl.normalize_games(self.db_file, str(csv_path))

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_window_constants_match_the_gate_doc(self):
        self.assertEqual(TARGET_SEASON_MIN, 2016)
        self.assertEqual(TARGET_SEASON_MAX, 2025)

    def test_pre_2016_games_excluded_as_targets(self):
        seasons = {g["season"] for g in _target_games(self.db_file, "NFL")}
        self.assertNotIn(2015, seasons)

    def test_2026_games_excluded_as_targets(self):
        seasons = {g["season"] for g in _target_games(self.db_file, "NFL")}
        self.assertNotIn(2026, seasons)

    def test_2016_and_2025_boundary_seasons_are_included(self):
        seasons = {g["season"] for g in _target_games(self.db_file, "NFL")}
        self.assertEqual(seasons, {2016, 2025})

    def test_pre_2016_and_2026_games_still_exist_in_normalized_games_as_history(self):
        # Excluded as *targets*, but not deleted -- 2015 remains available as
        # lookback history for an early-2016 target game, and 2026 remains
        # available for forward/live-paper validation once that phase begins.
        with closing(sqlite3.connect(self.db_file)) as conn:
            all_seasons = {r[0] for r in conn.execute("SELECT DISTINCT season FROM games")}
        self.assertEqual(all_seasons, {2015, 2016, 2025, 2026})


if __name__ == "__main__":
    unittest.main()
