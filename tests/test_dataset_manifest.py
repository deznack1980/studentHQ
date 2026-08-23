"""Priority 8/9 (docs/TRAINING_READINESS_10Y.md): regression tests for the
frozen NFL/NCAAF dataset manifest generator."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from sportsmodel.data_pipeline.normalize import nfl
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.data_pipeline.provenance import Provenance, write_provenance_sidecar
from sportsmodel.training_manifest import (
    TARGET_SEASON_MAX,
    TARGET_SEASON_MIN,
    build_league_manifest,
    write_league_manifest,
)


def _write_raw_with_provenance(path: Path, content: str, *, dataset_type: str) -> Path:
    path.write_text(content, encoding="utf-8")
    write_provenance_sidecar(path, Provenance(
        source="test-fixture", source_url="https://example.invalid/fixture",
        dataset_id="test", league="NFL", dataset_type=dataset_type, file_name=path.name,
        retrieved_at="2026-01-01T00:00:00+00:00", observed_at="2026-01-01T00:00:00+00:00",
        source_published_at=None, season=None, trust_status="trusted",
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    ))
    return path


class DatasetManifestTests(unittest.TestCase):
    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_ctx.name)
        self.db_file = str(self.tmp_path / "norm.db")
        apply_normalization_schema(self.db_file)

        games_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2015_01_BUF_KC,2015,REG,1,2015-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"
            "2016_01_BUF_KC,2016,REG,1,2016-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"
            "2025_04_KC_LAC,2025,REG,4,2025-09-28,Sunday,13:00,KC,27,LAC,24,Home\n"
            "2026_01_KC_BAL,2026,REG,1,2026-09-05,Sunday,13:00,KC,27,BAL,20,Home\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "games.csv", games_csv, dataset_type="schedules_results")
        nfl.normalize_games(self.db_file, str(csv_path))

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_included_seasons_bounded_to_2016_2025(self):
        manifest = build_league_manifest(self.db_file, league="NFL", dataset_version="v1")
        self.assertEqual(manifest.included_seasons, [2016, 2025])
        self.assertEqual(set(manifest.excluded_seasons_in_source), {2015, 2026})
        self.assertEqual(TARGET_SEASON_MIN, 2016)
        self.assertEqual(TARGET_SEASON_MAX, 2025)

    def test_feature_list_matches_nfl_registry(self):
        manifest = build_league_manifest(self.db_file, league="NFL", dataset_version="v1")
        self.assertIn("injury_burden_count", manifest.feature_list)  # NFL-only feature
        self.assertEqual(manifest.feature_list, sorted(manifest.feature_list))

    def test_regenerating_the_manifest_is_idempotent_modulo_identity_and_timestamp(self):
        first = build_league_manifest(self.db_file, league="NFL", dataset_version="v1")
        second = build_league_manifest(self.db_file, league="NFL", dataset_version="v1")
        first_dict = first.to_dict()
        second_dict = second.to_dict()
        for key in ("manifest_id", "generated_at"):
            del first_dict[key], second_dict[key]
        self.assertEqual(first_dict, second_dict)

    def test_write_league_manifest_produces_valid_json_at_the_expected_path(self):
        manifest = build_league_manifest(self.db_file, league="NCAAF", dataset_version="v1")
        out_path = write_league_manifest(manifest, out_dir=self.tmp_path / "manifests")
        self.assertTrue(out_path.exists())
        self.assertEqual(out_path.name, "football_v1_ncaaf_2016_2025.json")
        loaded = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["league"], "NCAAF")
        self.assertEqual(loaded["point_in_time_policy_version"], "football-pit-v1")


if __name__ == "__main__":
    unittest.main()
