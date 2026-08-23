"""Regression tests for the "no such table: sportsdata_mlb_historical_games"
incident documented in docs/mlb_pipeline_investigation.md.

build_mlb_features.py is a top-level script (no importable functions), and is
invoked by daily_run.py as `subprocess.run([sys.executable, path], cwd=repo_root)`,
so these tests exercise it the same way: as a subprocess against a controlled
sqlite db in an isolated temp directory.
"""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "build_mlb_features.py"


def _run(cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=str(cwd), capture_output=True, text=True,
    )


class BuildMlbFeaturesMissingTableTests(unittest.TestCase):
    def test_fails_clearly_when_source_table_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "sports_intelligence.db"
            sqlite3.connect(db_path).close()  # a db file that exists but has no tables

            result = _run(tmp_path)

            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback (most recent call last)", result.stdout + result.stderr)
            self.assertIn("sportsdata_mlb_historical_games", result.stdout + result.stderr)
            self.assertIn("historical_mlb_import.py", result.stdout + result.stderr)
            self.assertFalse((tmp_path / "mlb_features.csv").exists())

    def test_succeeds_and_produces_expected_columns_when_table_is_populated(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "sports_intelligence.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE sportsdata_mlb_historical_games "
                "(game_id INTEGER PRIMARY KEY, status TEXT, raw_json TEXT)"
            )
            final_game = {
                "GameID": 1, "Day": "2026-04-01", "HomeTeam": "NYY", "AwayTeam": "BOS",
                "HomeTeamRuns": 5, "AwayTeamRuns": 3, "HomeTeamMoneyLine": -150,
                "AwayTeamMoneyLine": 130, "PointSpread": -1.5, "OverUnder": 8.5,
                "HomeTeamStartingPitcher": "P1", "AwayTeamStartingPitcher": "P2",
                "StadiumID": 10, "ForecastTempLow": 55, "ForecastTempHigh": 70,
                "ForecastWindSpeed": 5,
            }
            not_final_game = {"GameID": 2, "HomeTeamRuns": None, "AwayTeamRuns": None}
            conn.execute(
                "INSERT INTO sportsdata_mlb_historical_games VALUES (1, 'Final', ?)",
                (json.dumps(final_game),),
            )
            conn.execute(
                "INSERT INTO sportsdata_mlb_historical_games VALUES (2, 'Scheduled', ?)",
                (json.dumps(not_final_game),),
            )
            conn.commit()
            conn.close()

            result = _run(tmp_path)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            output_csv = tmp_path / "mlb_features.csv"
            self.assertTrue(output_csv.exists())
            content = output_csv.read_text(encoding="utf-8")
            self.assertIn("home_win", content)
            self.assertIn("NYY", content)
            # only the 'Final' game should be present -- the scheduled one is filtered out
            self.assertEqual(content.count("\n"), 2)  # header + 1 data row


if __name__ == "__main__":
    unittest.main()
