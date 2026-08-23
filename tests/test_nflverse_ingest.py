import tempfile
import unittest
from pathlib import Path

from sportsmodel.data_pipeline.nflverse_ingest import ingest_nflverse_file
from sportsmodel.data_pipeline.nflverse_sources import (
    NflverseSourceEntry,
    iter_nflverse_sources,
    load_nflverse_sources,
)


class NflverseSourcesRegistryTests(unittest.TestCase):
    def test_repo_registry_loads_and_urls_resolve(self):
        raw = load_nflverse_sources()
        self.assertIn("nfl", raw)
        entries = list(iter_nflverse_sources())
        self.assertGreaterEqual(len(entries), 8)  # one per required dataset_type
        dataset_types = {e.dataset_type for e in entries}
        self.assertEqual(
            dataset_types,
            {
                "schedules_results", "play_by_play", "rosters", "player_stats",
                "snap_counts", "injuries", "depth_charts", "participation",
            },
        )
        for entry in entries:
            self.assertTrue(entry.source_url.startswith(
                "https://github.com/nflverse/nflverse-data/releases/download/"
            ))
            self.assertTrue(entry.source_url.endswith(entry.asset))

    def test_filters_by_dataset_type(self):
        # 2016-2025 backfill (TRAINING_READINESS_10Y phase): one entry per
        # season, not a single file, so this asserts the filter is correct
        # rather than pinning a stale single-season count.
        only_pbp = list(iter_nflverse_sources(dataset_type="play_by_play"))
        self.assertEqual(len(only_pbp), 10)
        self.assertTrue(all(entry.tag == "pbp" for entry in only_pbp))
        self.assertEqual(
            {entry.asset for entry in only_pbp},
            {f"play_by_play_{season}.csv" for season in range(2016, 2026)},
        )


class IngestNflverseFileTests(unittest.TestCase):
    """No network access -- the downloader is injected."""

    def _fake_downloader_factory(self, source_csv: Path):
        def _download(url: str) -> str:
            return str(source_csv)
        return _download

    def test_writes_immutable_raw_file_provenance_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_csv = tmp_path / "source.csv"
            source_csv.write_text(
                "season,home_team,away_team,home_score,away_score,spread_line\n"
                "2025,BUF,MIA,24,17,-2.5\n",
                encoding="utf-8",
            )
            entry = NflverseSourceEntry(
                league="NFL", dataset_type="schedules_results", tag="schedules",
                asset="games.csv", status="trusted", license="CC-BY 4.0",
                notes="test fixture",
            )
            data_root = tmp_path / "data"
            provenance, audit_report = ingest_nflverse_file(
                entry, data_root=data_root, downloader=self._fake_downloader_factory(source_csv),
            )

            raw_files = list((data_root / "raw" / "nfl" / "schedules_results").glob("*games.csv"))
            self.assertEqual(len(raw_files), 1)
            sidecar = raw_files[0].with_name(raw_files[0].name + ".provenance.json")
            self.assertTrue(sidecar.exists())

            self.assertEqual(provenance.dataset_id, "nflverse-data:schedules")
            self.assertEqual(provenance.trust_status, "trusted")
            self.assertIn("CC-BY 4.0", provenance.notes)
            self.assertEqual(provenance.row_count, 1)
            self.assertIsNotNone(provenance.sha256)

            self.assertIsNotNone(audit_report)
            self.assertIn("spread_line", audit_report.potential_leakage_columns)

    def test_source_url_is_constructed_correctly_and_passed_to_downloader(self):
        seen_urls = []

        def _download(url: str) -> str:
            seen_urls.append(url)
            path = Path(tempfile.mkstemp(suffix=".csv")[1])
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            return str(path)

        entry = NflverseSourceEntry(
            league="NFL", dataset_type="play_by_play", tag="pbp",
            asset="play_by_play_2025.csv", status="trusted",
        )
        with tempfile.TemporaryDirectory() as tmp:
            ingest_nflverse_file(entry, data_root=Path(tmp) / "data", downloader=_download)
        self.assertEqual(
            seen_urls,
            ["https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_2025.csv"],
        )


if __name__ == "__main__":
    unittest.main()
