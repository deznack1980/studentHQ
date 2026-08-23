import tempfile
import unittest
from pathlib import Path

from sportsmodel.data_pipeline.cfbfastr_ingest import ingest_cfbfastr_file
from sportsmodel.data_pipeline.cfbfastr_sources import (
    CfbfastrSourceEntry,
    iter_cfbfastr_sources,
    load_cfbfastr_sources,
)


class CfbfastrSourcesRegistryTests(unittest.TestCase):
    def test_repo_registry_loads_and_urls_resolve(self):
        raw = load_cfbfastr_sources()
        self.assertIn("ncaaf", raw)
        entries = list(iter_cfbfastr_sources())
        self.assertGreaterEqual(len(entries), 4)
        dataset_types = {e.dataset_type for e in entries}
        self.assertEqual(
            dataset_types,
            {"schedules_results", "play_by_play", "rosters", "player_stats"},
        )
        for entry in entries:
            self.assertTrue(
                entry.source_url.startswith("https://raw.githubusercontent.com/sportsdataverse/cfbfastR-data/")
            )
            self.assertTrue(entry.source_url.endswith(entry.filename))

    def test_empty_dataset_types_are_explicit_not_silently_missing(self):
        raw = load_cfbfastr_sources()
        # rankings/injuries/team_statistics must be present as explicit empty
        # gaps in the registry, not simply absent from the file.
        self.assertIn("rankings", raw["ncaaf"])
        self.assertEqual(raw["ncaaf"]["rankings"], [])
        self.assertIn("injuries", raw["ncaaf"])
        self.assertEqual(raw["ncaaf"]["injuries"], [])
        self.assertIn("team_statistics", raw["ncaaf"])
        self.assertEqual(raw["ncaaf"]["team_statistics"], [])

    def test_filters_by_dataset_type(self):
        # 2016-2021 backfill (TRAINING_READINESS_10Y phase) -- PBP is capped
        # at 2021 because cfbfastR-data has no 2022-2025 files upstream (a
        # real, documented source gap, not a scoping choice).
        only_pbp = list(iter_cfbfastr_sources(dataset_type="play_by_play"))
        self.assertEqual(len(only_pbp), 6)
        self.assertTrue(all("play_by_play" in entry.path for entry in only_pbp))


class IngestCfbfastrFileTests(unittest.TestCase):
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
                "season,home_team,away_team,home_points,away_points,spread\n"
                "2025,Michigan,Ohio State,30,24,-3.5\n",
                encoding="utf-8",
            )
            entry = CfbfastrSourceEntry(
                league="NCAAF", dataset_type="schedules_results",
                repo="sportsdataverse/cfbfastR-data",
                path="schedules/csv/cfb_schedules_2025.csv",
                status="trusted", license="test-license", notes="test fixture",
            )
            data_root = tmp_path / "data"
            provenance, audit_report = ingest_cfbfastr_file(
                entry, data_root=data_root, downloader=self._fake_downloader_factory(source_csv),
            )

            raw_files = list((data_root / "raw" / "ncaaf" / "schedules_results").glob("*cfb_schedules_2025.csv"))
            self.assertEqual(len(raw_files), 1)
            sidecar = raw_files[0].with_name(raw_files[0].name + ".provenance.json")
            self.assertTrue(sidecar.exists())

            self.assertEqual(provenance.dataset_id, "cfbfastr-data:schedules/csv/cfb_schedules_2025.csv")
            self.assertEqual(provenance.trust_status, "trusted")
            self.assertIn("test-license", provenance.notes)
            self.assertEqual(provenance.row_count, 1)
            self.assertIsNotNone(provenance.sha256)

            self.assertIsNotNone(audit_report)
            self.assertIn("spread", audit_report.potential_leakage_columns)

    def test_source_url_is_constructed_correctly(self):
        seen_urls = []

        def _download(url: str) -> str:
            seen_urls.append(url)
            path = Path(tempfile.mkstemp(suffix=".csv")[1])
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            return str(path)

        entry = CfbfastrSourceEntry(
            league="NCAAF", dataset_type="rosters", repo="sportsdataverse/cfbfastR-data",
            path="rosters/csv/cfb_rosters_2025.csv", status="trusted",
        )
        with tempfile.TemporaryDirectory() as tmp:
            ingest_cfbfastr_file(entry, data_root=Path(tmp) / "data", downloader=_download)
        self.assertEqual(
            seen_urls,
            ["https://raw.githubusercontent.com/sportsdataverse/cfbfastR-data/main/rosters/csv/cfb_rosters_2025.csv"],
        )


if __name__ == "__main__":
    unittest.main()
