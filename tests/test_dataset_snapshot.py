import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.dataset_snapshot import build_dataset_snapshot, write_dataset_snapshot
from sportsmodel.data_pipeline.normalize import nfl
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.data_pipeline.provenance import Provenance, write_provenance_sidecar


def _write_raw_with_provenance(path: Path, content: str, *, league: str, dataset_type: str) -> Path:
    import hashlib
    path.write_text(content, encoding="utf-8")
    write_provenance_sidecar(path, Provenance(
        source="test-fixture", source_url="https://example.invalid/fixture",
        dataset_id="test", league=league, dataset_type=dataset_type, file_name=path.name,
        retrieved_at="2026-01-01T00:00:00+00:00", observed_at="2026-01-01T00:00:00+00:00",
        source_published_at=None, season=None, trust_status="trusted",
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    ))
    return path


class DatasetSnapshotTests(unittest.TestCase):
    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_ctx.name)
        self.db_file = str(self.tmp_path / "norm.db")
        apply_normalization_schema(self.db_file)
        games_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_01_BUF_KC,2025,REG,1,2025-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "games.csv", games_csv, league="NFL", dataset_type="schedules_results")
        nfl.normalize_games(self.db_file, str(csv_path))

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_snapshot_captures_leagues_seasons_and_lineage(self):
        snap = build_dataset_snapshot(
            self.db_file, dataset_version="v-test", feature_set_version="fs-v0",
            cutoff_policy_version="v1-strict-prior-game",
        )
        self.assertEqual(snap.leagues, ["NFL"])
        self.assertEqual(snap.seasons, {"NFL": [2025]})
        self.assertGreaterEqual(snap.canonical_schema_version, 1)
        self.assertEqual(len(snap.source_provenance), 1)
        self.assertEqual(snap.row_count, 1)  # one games row
        self.assertEqual(snap.quarantine_count, 0)

    def test_snapshot_is_persisted_and_retrievable(self):
        snap = build_dataset_snapshot(
            self.db_file, dataset_version="v-test", feature_set_version="fs-v0",
            cutoff_policy_version="v1-strict-prior-game",
        )
        snapshot_id = write_dataset_snapshot(self.db_file, snap)
        with closing(sqlite3.connect(self.db_file)) as conn:
            row = conn.execute(
                "SELECT dataset_version, row_count FROM dataset_snapshots WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchone()
        self.assertEqual(row, ("v-test", 1))

    def test_two_snapshots_of_identical_state_have_identical_content_except_identity_and_timing(self):
        snap1 = build_dataset_snapshot(
            self.db_file, dataset_version="v-test", feature_set_version="fs-v0",
            cutoff_policy_version="v1-strict-prior-game",
        )
        snap2 = build_dataset_snapshot(
            self.db_file, dataset_version="v-test", feature_set_version="fs-v0",
            cutoff_policy_version="v1-strict-prior-game",
        )
        self.assertEqual(snap1.leagues, snap2.leagues)
        self.assertEqual(snap1.seasons, snap2.seasons)
        self.assertEqual(snap1.row_count, snap2.row_count)
        self.assertEqual(snap1.quarantine_count, snap2.quarantine_count)
        self.assertEqual(snap1.source_provenance, snap2.source_provenance)
        self.assertEqual(snap1.git_commit_sha, snap2.git_commit_sha)
        self.assertNotEqual(snap1.snapshot_id, snap2.snapshot_id)  # each build is its own identity


if __name__ == "__main__":
    unittest.main()
