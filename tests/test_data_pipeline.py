import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

from sportsmodel.data_pipeline.audit import audit_dataframe, write_audit_report
from sportsmodel.data_pipeline.hf_ingest import ingest_hf_file
from sportsmodel.data_pipeline.provenance import (
    Provenance,
    read_provenance_sidecar,
    write_provenance_sidecar,
)
from sportsmodel.data_pipeline.sources import SourceEntry, iter_configured_sources, load_sources
from sportsmodel.migrations import apply_migrations


class ProvenanceTests(unittest.TestCase):
    def test_round_trips_through_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_file = Path(tmp) / "20260101T000000__games.csv"
            data_file.write_text("a,b\n1,2\n", encoding="utf-8")
            provenance = Provenance(
                source="huggingface:acme/nfl",
                source_url="https://huggingface.co/datasets/acme/nfl",
                dataset_id="acme/nfl",
                league="NFL",
                dataset_type="schedules_results",
                file_name=data_file.name,
                retrieved_at="2026-01-01T00:00:00+00:00",
                observed_at="2026-01-01T00:00:00+00:00",
                source_published_at=None,
                season=None,
                row_count=1,
            )
            sidecar = write_provenance_sidecar(data_file, provenance)
            self.assertTrue(sidecar.exists())
            loaded = read_provenance_sidecar(sidecar)
            self.assertEqual(loaded, provenance)


class AuditDataframeTests(unittest.TestCase):
    def test_detects_leakage_missingness_duplicates_and_team_anomalies(self):
        df = pd.DataFrame(
            {
                "schedule_season": [2023, 2023, 2023, 2023],
                "home_team": ["Arizona Cardinals", "Dallas Cowboys ", "Dallas Cowboys", "Arizona Cardinals"],
                "away_team": ["Dallas Cowboys", "Arizona Cardinals", "Arizona Cardinals", "Dallas Cowboys"],
                "score_home": [20, 17, 17, None],
                "score_away": [17, 20, 20, None],
                "spread_favorite": [-3.0, -3.0, -3.0, -3.0],
                "commence_time": ["2023-09-10", "2023-09-17", "2023-09-17", "2023-09-24"],
            }
        )
        # exact duplicate row
        df = pd.concat([df, df.iloc[[2]]], ignore_index=True)

        report = audit_dataframe(
            df,
            dataset_source="huggingface:test/nfl",
            source_url="https://huggingface.co/datasets/test/nfl",
            league="nfl",
            dataset_type="schedules_results",
            trust_status="unverified",
            trust_notes="synthetic fixture",
        )

        self.assertEqual(report.row_count, 5)
        self.assertEqual(report.league, "NFL")
        self.assertIn("spread_favorite", report.potential_leakage_columns)
        self.assertNotIn("home_team", report.potential_leakage_columns)
        self.assertIn("score_home", report.target_columns_found)
        self.assertIn("commence_time", report.timestamp_columns_found)
        self.assertEqual(report.seasons_covered, [2023])
        self.assertGreaterEqual(report.duplicate_row_count, 1)
        self.assertGreater(report.missingness_pct["score_home"], 0.0)
        anomalies = report.team_name_anomalies.get("home_team", [])
        self.assertTrue(any("whitespace" in a for a in anomalies))

    def test_handles_empty_dataframe_without_raising(self):
        df = pd.DataFrame(columns=["home_team", "away_team"])
        report = audit_dataframe(
            df, dataset_source="x", source_url="y", league="NCAAF", dataset_type="rosters",
        )
        self.assertEqual(report.row_count, 0)
        self.assertEqual(report.missingness_pct["home_team"], 100.0)

    def test_write_audit_report_produces_json_and_markdown(self):
        df = pd.DataFrame({"home_team": ["A"], "away_team": ["B"], "season": [2024]})
        report = audit_dataframe(
            df, dataset_source="x", source_url="y", league="NFL", dataset_type="schedules_results",
        )
        with tempfile.TemporaryDirectory() as tmp:
            json_path, md_path = write_audit_report(report, data_root=tmp)
            self.assertTrue(json_path.exists())
            self.assertTrue(md_path.exists())
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["league"], "NFL")
            self.assertIn("Dataset audit", md_path.read_text(encoding="utf-8"))


class SourcesRegistryTests(unittest.TestCase):
    def test_repo_sources_yaml_loads_and_every_status_is_valid(self):
        raw = load_sources()
        self.assertIn("nfl", raw)
        self.assertIn("ncaaf", raw)
        entries = list(iter_configured_sources())
        self.assertGreater(len(entries), 0)
        for entry in entries:
            self.assertIn(entry.status, ("unverified", "trusted", "rejected"))
            self.assertTrue(entry.repo_id)
            self.assertTrue(entry.source_url.startswith("https://"))

    def test_filters_by_league_and_dataset_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources_file = Path(tmp) / "sources.yaml"
            sources_file.write_text(
                """
nfl:
  schedules_results:
    - repo_id: a/b
      filename: f.csv
      source_url: https://huggingface.co/datasets/a/b
      status: unverified
  rosters: []
ncaaf:
  schedules_results:
    - repo_id: c/d
      filename: g.csv
      source_url: https://huggingface.co/datasets/c/d
      status: trusted
""",
                encoding="utf-8",
            )
            nfl_only = list(iter_configured_sources(sources_file, league="nfl"))
            self.assertEqual(len(nfl_only), 1)
            self.assertEqual(nfl_only[0].repo_id, "a/b")

            trusted_only = list(iter_configured_sources(sources_file, status="trusted"))
            self.assertEqual(len(trusted_only), 1)
            self.assertEqual(trusted_only[0].league, "NCAAF")

    def test_rejects_invalid_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources_file = Path(tmp) / "sources.yaml"
            sources_file.write_text(
                """
nfl:
  schedules_results:
    - repo_id: a/b
      filename: f.csv
      source_url: https://huggingface.co/datasets/a/b
      status: definitely-not-valid
""",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                list(iter_configured_sources(sources_file))


class IngestHfFileTests(unittest.TestCase):
    """Exercises the ingestion layer with an injected downloader -- no network access."""

    def _fake_downloader_factory(self, source_csv: Path):
        def _download(*, repo_id, filename, repo_type, revision):
            return str(source_csv)
        return _download

    def test_writes_immutable_raw_file_provenance_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_csv = tmp_path / "source.csv"
            source_csv.write_text(
                "season,home_team,away_team,score_home,score_away,spread_favorite\n"
                "2024,Buffalo Bills,Miami Dolphins,24,17,-2.5\n",
                encoding="utf-8",
            )
            entry = SourceEntry(
                league="NFL",
                dataset_type="schedules_results",
                repo_id="fake/repo",
                filename="games.csv",
                source_url="https://huggingface.co/datasets/fake/repo",
                status="unverified",
                notes="test fixture",
            )
            data_root = tmp_path / "data"
            provenance, audit_report = ingest_hf_file(
                entry,
                data_root=data_root,
                downloader=self._fake_downloader_factory(source_csv),
            )

            raw_files = list((data_root / "raw" / "nfl" / "schedules_results").glob("*games.csv"))
            self.assertEqual(len(raw_files), 1)
            sidecar = raw_files[0].with_name(raw_files[0].name + ".provenance.json")
            self.assertTrue(sidecar.exists())

            self.assertEqual(provenance.dataset_id, "fake/repo")
            self.assertEqual(provenance.row_count, 1)
            self.assertIsNotNone(provenance.sha256)

            self.assertIsNotNone(audit_report)
            self.assertIn("spread_favorite", audit_report.potential_leakage_columns)
            audit_files = list((data_root / "audit" / "nfl").glob("schedules_results__*.json"))
            self.assertEqual(len(audit_files), 1)

    def test_refuses_to_overwrite_existing_raw_file(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_csv = tmp_path / "source.csv"
            source_csv.write_text("a,b\n1,2\n", encoding="utf-8")
            entry = SourceEntry(
                league="NFL", dataset_type="rosters", repo_id="fake/repo",
                filename="roster.csv", source_url="https://huggingface.co/datasets/fake/repo",
                status="unverified",
            )
            data_root = tmp_path / "data"
            downloader = self._fake_downloader_factory(source_csv)
            with patch("sportsmodel.data_pipeline.ingest_core._utc_now", return_value="2026-01-01T00:00:00+00:00"):
                ingest_hf_file(entry, data_root=data_root, downloader=downloader)
                with self.assertRaises(FileExistsError):
                    ingest_hf_file(entry, data_root=data_root, downloader=downloader)

    def test_logs_to_canonical_data_ingestion_runs_table_when_db_file_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_csv = tmp_path / "source.csv"
            source_csv.write_text("season,home_team,away_team\n2024,A,B\n", encoding="utf-8")
            entry = SourceEntry(
                league="NFL", dataset_type="schedules_results", repo_id="fake/repo",
                filename="games.csv", source_url="https://huggingface.co/datasets/fake/repo",
                status="unverified",
            )
            db_file = str(tmp_path / "sportsmodel.db")
            apply_migrations(db_file)
            ingest_hf_file(
                entry, data_root=tmp_path / "data", db_file=db_file,
                downloader=self._fake_downloader_factory(source_csv),
            )
            with closing(sqlite3.connect(db_file)) as conn:
                row = conn.execute(
                    "SELECT provider, league_id, dataset, status, rows_received FROM data_ingestion_runs"
                ).fetchone()
            self.assertEqual(row, ("huggingface:fake/repo", "NFL", "schedules_results", "succeeded", 1))

    def test_failed_download_is_logged_and_raised(self):
        def _boom(**kwargs):
            raise RuntimeError("network is down")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            entry = SourceEntry(
                league="NFL", dataset_type="schedules_results", repo_id="fake/repo",
                filename="games.csv", source_url="https://huggingface.co/datasets/fake/repo",
                status="unverified",
            )
            db_file = str(tmp_path / "sportsmodel.db")
            apply_migrations(db_file)
            with self.assertRaises(RuntimeError):
                ingest_hf_file(entry, data_root=tmp_path / "data", db_file=db_file, downloader=_boom)
            with closing(sqlite3.connect(db_file)) as conn:
                row = conn.execute("SELECT status, error_message FROM data_ingestion_runs").fetchone()
            self.assertEqual(row[0], "failed")
            self.assertIn("network is down", row[1])


if __name__ == "__main__":
    unittest.main()
