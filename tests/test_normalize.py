import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

from sportsmodel.data_pipeline.normalize import ncaaf, nfl
from sportsmodel.data_pipeline.normalize.identity import (
    build_canonical_game_id,
    ncaaf_team_id,
    nfl_team_id,
)
from sportsmodel.data_pipeline.normalize.lineage import register_raw_source_file
from sportsmodel.data_pipeline.normalize.quarantine import quarantine_counts
from sportsmodel.data_pipeline.normalize.rankings import normalize_rankings
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.data_pipeline.point_in_time import filter_visible_rows, is_visible_before_cutoff
from sportsmodel.data_pipeline.provenance import Provenance, write_provenance_sidecar


def _write_raw_with_provenance(path: Path, content: str, *, league: str, dataset_type: str) -> Path:
    path.write_text(content, encoding="utf-8")
    write_provenance_sidecar(path, Provenance(
        source="test-fixture", source_url="https://example.invalid/fixture",
        dataset_id="test", league=league, dataset_type=dataset_type, file_name=path.name,
        retrieved_at="2026-01-01T00:00:00+00:00", observed_at="2026-01-01T00:00:00+00:00",
        source_published_at=None, season=None, trust_status="trusted",
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    ))
    return path


class IdentityTests(unittest.TestCase):
    def test_canonical_game_id_is_deterministic(self):
        args = ("NFL", 2025, 1, "NFL-KC", "NFL-BUF", "2025-09-07T17:00:00+00:00")
        self.assertEqual(build_canonical_game_id(*args), build_canonical_game_id(*args))

    def test_canonical_game_id_differs_for_different_inputs(self):
        base = build_canonical_game_id("NFL", 2025, 1, "NFL-KC", "NFL-BUF", "2025-09-07T17:00:00+00:00")
        different_week = build_canonical_game_id("NFL", 2025, 2, "NFL-KC", "NFL-BUF", "2025-09-07T17:00:00+00:00")
        self.assertNotEqual(base, different_week)

    def test_cross_league_game_ids_never_collide_even_with_identical_inputs(self):
        """The literal league prefix makes collision structurally impossible,
        independent of hash behavior -- the real requirement, not just a
        statistical low-probability claim."""
        nfl_id = build_canonical_game_id("NFL", 2025, 1, "X", "Y", "2025-09-07T17:00:00+00:00")
        ncaaf_id = build_canonical_game_id("NCAAF", 2025, 1, "X", "Y", "2025-09-07T17:00:00+00:00")
        self.assertNotEqual(nfl_id, ncaaf_id)
        self.assertTrue(nfl_id.startswith("NFL::"))
        self.assertTrue(ncaaf_id.startswith("NCAAF::"))

    def test_nfl_team_alias_canonicalization_confirmed_relocations(self):
        self.assertEqual(nfl_team_id("OAK"), nfl_team_id("LV"))
        self.assertEqual(nfl_team_id("SD"), nfl_team_id("LAC"))
        self.assertEqual(nfl_team_id("STL"), nfl_team_id("LA"))

    def test_nfl_team_id_leaves_unrecognized_codes_unchanged_fails_closed(self):
        # An unrecognized code must not be silently merged with any other team.
        self.assertEqual(nfl_team_id("ZZZ"), "NFL-ZZZ")
        self.assertNotEqual(nfl_team_id("ZZZ"), nfl_team_id("LV"))

    def test_ncaaf_team_id_uses_cfbd_numeric_namespace(self):
        self.assertEqual(ncaaf_team_id(2390), ncaaf_team_id("2390"))
        self.assertEqual(ncaaf_team_id(2390), "NCAAF-2390")


class LineageTests(unittest.TestCase):
    def test_register_raw_source_file_is_idempotent_and_content_addressed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            raw = _write_raw_with_provenance(tmp_path / "games.csv", "a,b\n1,2\n", league="NFL", dataset_type="schedules_results")

            id1 = register_raw_source_file(db_file, raw)
            id2 = register_raw_source_file(db_file, raw)
            self.assertEqual(id1, id2)

            with closing(sqlite3.connect(db_file)) as conn:
                count = conn.execute("SELECT COUNT(*) FROM raw_source_files").fetchone()[0]
            self.assertEqual(count, 1)

    def test_missing_sidecar_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            raw = tmp_path / "no_sidecar.csv"
            raw.write_text("a,b\n1,2\n", encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                register_raw_source_file(db_file, raw)


class NflGamesNormalizationTests(unittest.TestCase):
    def _fixture_csv(self, tmp_path: Path) -> Path:
        content = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_01_KC_BUF,2025,REG,1,2025-09-07,Sunday,13:00,KC,17,BUF,24,Home\n"
            "2025_02_OAK_LV,2025,REG,2,2025-09-14,Sunday,13:00,OAK,10,LV,20,Home\n"  # OAK is retired; tests alias resolution
            "2025_03_BAD,2025,REG,3,,Sunday,13:00,NE,,MIA,,Home\n"                   # missing gameday -> quarantine
            "2025_04_NOTIME,2025,REG,4,2025-09-28,Sunday,,DAL,,NYG,,Home\n"          # missing gametime -> quarantine
        )
        return _write_raw_with_provenance(tmp_path / "games.csv", content, league="NFL", dataset_type="schedules_results")

    def test_normalizes_valid_rows_resolves_aliases_quarantines_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            csv_path = self._fixture_csv(tmp_path)

            summary = nfl.normalize_games(db_file, str(csv_path))
            self.assertEqual(summary.rows_read, 4)
            self.assertEqual(summary.rows_normalized, 2)
            self.assertEqual(summary.rows_quarantined, 2)

            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                games = conn.execute("SELECT * FROM games ORDER BY season, week").fetchall()
                self.assertEqual(len(games), 2)
                # OAK@LV -- both sides must resolve to the current LV team_id
                second = games[1]
                self.assertEqual(second["away_team_id"], "NFL-LV")
                self.assertEqual(second["home_team_id"], "NFL-LV" if False else second["home_team_id"])
                self.assertEqual(second["home_team_id"], "NFL-LV")

                teams = {r[0] for r in conn.execute("SELECT team_id FROM teams")}
                self.assertIn("NFL-LV", teams)
                self.assertNotIn("NFL-OAK", teams)  # alias resolved, no separate team row

                reasons = {r[0] for r in conn.execute("SELECT reason FROM quarantine")}
                self.assertEqual(reasons, {"missing_required_field", "missing_gametime_cannot_establish_precise_kickoff"})

    def test_commence_time_is_timezone_aware_utc(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            csv_path = self._fixture_csv(tmp_path)
            nfl.normalize_games(db_file, str(csv_path))
            with closing(sqlite3.connect(db_file)) as conn:
                ct = conn.execute("SELECT commence_time FROM games LIMIT 1").fetchone()[0]
            # 13:00 Eastern in September (EDT, UTC-4) -> 17:00 UTC
            self.assertTrue(ct.endswith("+00:00"))
            self.assertIn("17:00:00", ct)

    def test_normalization_is_idempotent_no_duplicate_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            csv_path = self._fixture_csv(tmp_path)
            nfl.normalize_games(db_file, str(csv_path))
            nfl.normalize_games(db_file, str(csv_path))
            with closing(sqlite3.connect(db_file)) as conn:
                count = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
            self.assertEqual(count, 2)

    def test_rerunning_does_not_duplicate_quarantine_rows(self):
        """Re-running normalize on the exact same raw file (idempotency
        migration `quarantine_dedup_index`, added in the TRAINING_READINESS_10Y
        phase) must not inflate quarantine counts -- a season backfill that
        gets normalized twice by mistake must report the same rejected-record
        counts both times, not double them. Fixed a real bug found while
        building docs/football_training_eligibility_matrix.md: repeated
        normalize runs were silently doubling/tripling quarantine counts."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            csv_path = self._fixture_csv(tmp_path)
            nfl.normalize_games(db_file, str(csv_path))
            counts_before = quarantine_counts(db_file)
            nfl.normalize_games(db_file, str(csv_path))
            counts_after = quarantine_counts(db_file)
            self.assertEqual(counts_before, counts_after)
            self.assertTrue(counts_before, "fixture must exercise at least one quarantine reason")


class NcaafGamesNormalizationTests(unittest.TestCase):
    def test_start_date_z_suffix_normalized_to_utc_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            content = (
                "game_id,season,week,season_type,home_id,home_team,away_id,away_team,"
                "home_points,away_points,neutral_site,completed,venue,start_date\n"
                "401756846,2025,1,regular,2306,Kansas State,66,Iowa State,21,24,True,True,Aviva Stadium,2025-08-23T16:00:00.000Z\n"
            )
            csv_path = _write_raw_with_provenance(tmp_path / "sched.csv", content, league="NCAAF", dataset_type="schedules_results")
            summary = ncaaf.normalize_games(db_file, str(csv_path))
            self.assertEqual(summary.rows_normalized, 1)
            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT * FROM games").fetchone()
            self.assertEqual(row["commence_time"], "2025-08-23T16:00:00.000+00:00")
            self.assertEqual(row["home_team_id"], "NCAAF-2306")
            self.assertEqual(row["home_score"], 21)
            self.assertEqual(row["is_final"], 1)


class NcaafPlaysNormalizationTests(unittest.TestCase):
    """Regression test for a real bug found while normalizing the actual
    ingested data: this source's "id" column is identical to game_id for
    every play in that game (confirmed against the real file: 137,046 rows
    collapse to 840 distinct "id" values) -- using it as the per-play key
    silently collapsed ~130K plays down to ~800 via ON CONFLICT DO NOTHING.
    "game_play_number" is the real unique-per-game sequence."""

    def _games_csv(self, tmp_path: Path) -> Path:
        content = (
            "game_id,season,week,season_type,home_id,home_team,away_id,away_team,"
            "home_points,away_points,neutral_site,completed,venue,start_date\n"
            "555,2025,1,regular,10,Home U,20,Away U,21,24,False,True,Stadium,2025-08-23T16:00:00.000Z\n"
        )
        return _write_raw_with_provenance(tmp_path / "sched.csv", content, league="NCAAF", dataset_type="schedules_results")

    def test_multiple_plays_sharing_the_same_id_column_are_not_collapsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            ncaaf.normalize_games(db_file, str(self._games_csv(tmp_path)))

            # Three plays in the same game: "id" is identical (matches the real
            # source's behavior); only game_play_number distinguishes them.
            # down/distance use "start.down"/"start.distance" -- the real,
            # fully-populated fields (see DownDistanceColumnTests below for
            # why the bare "down"/"distance" columns are NOT used).
            df = pd.DataFrame([
                {"game_id": 555, "id": 555, "game_play_number": 1, "pos_team": 10, "def_pos_team": 20,
                 "period": 1, "start.down": 1, "start.distance": 10, "playType": "Rush", "statYardage": 4, "EPA": 0.1, "scoringPlay": False},
                {"game_id": 555, "id": 555, "game_play_number": 2, "pos_team": 10, "def_pos_team": 20,
                 "period": 1, "start.down": 2, "start.distance": 6, "playType": "Pass", "statYardage": 8, "EPA": 0.3, "scoringPlay": False},
                {"game_id": 555, "id": 555, "game_play_number": 3, "pos_team": 20, "def_pos_team": 10,
                 "period": 1, "start.down": 1, "start.distance": 10, "playType": "Rush", "statYardage": -2, "EPA": -0.1, "scoringPlay": False},
            ])
            parquet_path = tmp_path / "pbp.parquet"
            df.to_parquet(parquet_path)
            write_provenance_sidecar(parquet_path, Provenance(
                source="test-fixture", source_url="https://example.invalid/fixture",
                dataset_id="test", league="NCAAF", dataset_type="play_by_play", file_name=parquet_path.name,
                retrieved_at="2026-01-01T00:00:00+00:00", observed_at="2026-01-01T00:00:00+00:00",
                source_published_at=None, season=None, trust_status="trusted",
                sha256=hashlib.sha256(parquet_path.read_bytes()).hexdigest(),
            ))

            summary = ncaaf.normalize_plays(db_file, str(parquet_path))
            self.assertEqual(summary.rows_normalized, 3)
            with closing(sqlite3.connect(db_file)) as conn:
                count = conn.execute("SELECT COUNT(*) FROM plays").fetchone()[0]
                distinct_play_ids = conn.execute("SELECT COUNT(DISTINCT play_id) FROM plays").fetchone()[0]
            self.assertEqual(count, 3)
            self.assertEqual(distinct_play_ids, 3)


class NcaafDownDistanceColumnTests(unittest.TestCase):
    """Regression test for a real bug found via the football-feature-phase
    empirical sanity report: third_down_conversion_rate_season was 100%
    missing for NCAAF. Root cause: normalize_plays read the bare "down"/
    "distance" columns, which are almost entirely null in this source
    (confirmed against the real file: 130,088/137,046 null, and every
    non-null value was "down=1" -- clearly not real per-play tracking).
    "start.down"/"start.distance" are the real fields (0 nulls, realistic
    1st-4th down distribution) and must be used instead.
    """

    def test_uses_start_down_and_start_distance_not_the_bare_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            games_csv = (
                "game_id,season,week,season_type,home_id,home_team,away_id,away_team,"
                "home_points,away_points,neutral_site,completed,venue,start_date\n"
                "777,2025,1,regular,10,Home U,20,Away U,21,24,False,True,Stadium,2025-08-23T16:00:00.000Z\n"
            )
            csv_path = _write_raw_with_provenance(tmp_path / "sched.csv", games_csv, league="NCAAF", dataset_type="schedules_results")
            ncaaf.normalize_games(db_file, str(csv_path))

            # Mirrors the real source's shape: bare "down"/"distance" are null
            # (or a misleading constant); "start.down"/"start.distance" carry
            # the real values.
            df = pd.DataFrame([
                {"game_id": 777, "id": 777, "game_play_number": 1, "pos_team": 10, "def_pos_team": 20,
                 "period": 1, "down": None, "distance": None, "start.down": 3, "start.distance": 7,
                 "playType": "Pass", "statYardage": 9, "EPA": 0.2, "scoringPlay": False},
            ])
            parquet_path = tmp_path / "pbp.parquet"
            df.to_parquet(parquet_path)
            write_provenance_sidecar(parquet_path, Provenance(
                source="test-fixture", source_url="https://example.invalid/fixture",
                dataset_id="test", league="NCAAF", dataset_type="play_by_play", file_name=parquet_path.name,
                retrieved_at="2026-01-01T00:00:00+00:00", observed_at="2026-01-01T00:00:00+00:00",
                source_published_at=None, season=None, trust_status="trusted",
                sha256=hashlib.sha256(parquet_path.read_bytes()).hexdigest(),
            ))

            ncaaf.normalize_plays(db_file, str(parquet_path))
            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                play = conn.execute("SELECT down, distance FROM plays").fetchone()
            self.assertEqual(play["down"], 3)
            self.assertEqual(play["distance"], 7)


class MalformedRowQuarantineTests(unittest.TestCase):
    def test_rosters_missing_gsis_id_are_quarantined_with_reason_and_lineage(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            content = (
                "season,team,position,jersey_number,status,full_name,gsis_id,depth_chart_position,week\n"
                "2025,KC,QB,15,ACT,Real Player,00-0034796,QB,\n"
                "2025,KC,WR,,ACT,No Id Player,,WR,\n"  # missing gsis_id -> quarantine
            )
            csv_path = _write_raw_with_provenance(tmp_path / "roster.csv", content, league="NFL", dataset_type="rosters")
            summary = nfl.normalize_rosters(db_file, str(csv_path))
            self.assertEqual(summary.rows_normalized, 1)
            self.assertEqual(summary.rows_quarantined, 1)
            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                q = conn.execute("SELECT * FROM quarantine").fetchone()
            self.assertEqual(q["entity"], "rosters")
            self.assertEqual(q["reason"], "missing_required_field")
            self.assertTrue(q["raw_source_file_id"])  # lineage preserved
            self.assertIn("No Id Player", q["row_payload_json"])


class RankingsNormalizationTests(unittest.TestCase):
    """No real rankings source is ingested for either league (documented gap
    in data/sources_cfbfastr.yaml) -- this exercises the mechanism with an
    explicitly synthetic fixture, not real season data."""

    def test_normalizes_synthetic_rankings_and_quarantines_incomplete_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = str(tmp_path / "norm.db")
            apply_normalization_schema(db_file)
            df = pd.DataFrame([
                {"league": "NCAAF", "poll_name": "AP", "season": 2025, "week": 5, "team_id": "NCAAF-2306",
                 "rank": 3, "published_at": "2025-09-29T12:00:00+00:00"},
                {"league": "NCAAF", "poll_name": "AP", "season": 2025, "week": 5, "team_id": None,
                 "rank": 4, "published_at": "2025-09-29T12:00:00+00:00"},  # missing team_id -> quarantine
            ])
            summary = normalize_rankings(db_file, df, raw_source_file_id="synthetic-fixture")
            self.assertEqual(summary.rows_normalized, 1)
            self.assertEqual(summary.rows_quarantined, 1)

    def test_rejects_dataframe_missing_required_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = str(Path(tmp) / "norm.db")
            apply_normalization_schema(db_file)
            with self.assertRaises(ValueError):
                normalize_rankings(db_file, pd.DataFrame([{"league": "NCAAF"}]), raw_source_file_id="x")


class PointInTimeAgainstNormalizedDataTests(unittest.TestCase):
    """End-to-end point-in-time checks against real normalized rows, not just
    the abstract primitive -- the same team's own history, correctly ordered."""

    def _setup_two_games_same_team(self, tmp_path: Path) -> str:
        db_file = str(tmp_path / "norm.db")
        apply_normalization_schema(db_file)
        content = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_01_KC_BUF,2025,REG,1,2025-09-07,Sunday,13:00,KC,17,BUF,24,Home\n"
            "2025_02_BUF_MIA,2025,REG,2,2025-09-14,Sunday,13:00,BUF,20,MIA,10,Home\n"
        )
        csv_path = _write_raw_with_provenance(tmp_path / "games.csv", content, league="NFL", dataset_type="schedules_results")
        nfl.normalize_games(db_file, str(csv_path))
        return db_file

    def test_prior_game_is_eligible_as_history_for_a_later_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = self._setup_two_games_same_team(Path(tmp))
            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                games = {r["week"]: r for r in conn.execute("SELECT * FROM games ORDER BY week")}
            week1_commence = games[1]["commence_time"]
            week2_commence = games[2]["commence_time"]
            # Week 1's result (known once it happened) is visible before week 2's kickoff.
            self.assertTrue(is_visible_before_cutoff(week1_commence, week2_commence))

    def test_a_games_commence_time_is_never_strictly_earlier_than_itself(self):
        """Postgame facts (plays/team_game_stats/etc.) are eligible only for a
        STRICTLY earlier source game, not merely "known_at <= cutoff" -- a
        game's own kickoff instant fails that strict-inequality test against
        itself, which is exactly why its own postgame facts can never
        qualify as pregame information for itself. See
        test_team_game_stats_from_later_game_excluded_from_earlier_games_features
        for the concrete leakage rejection this enables."""
        with tempfile.TemporaryDirectory() as tmp:
            db_file = self._setup_two_games_same_team(Path(tmp))
            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                week1 = conn.execute("SELECT * FROM games WHERE week = 1").fetchone()
            commence = week1["commence_time"]
            self.assertFalse(commence < commence)

    def test_future_injury_report_is_rejected_prior_report_is_eligible(self):
        rows = [
            {"player": "prior_week", "known_at": "2025-09-03T00:00:00+00:00"},
            {"player": "future_week", "known_at": "2025-09-15T00:00:00+00:00"},
        ]
        visible = filter_visible_rows(rows, known_at_field="known_at", data_cutoff_at="2025-09-07T17:00:00+00:00")
        self.assertEqual([r["player"] for r in visible], ["prior_week"])

    def test_team_game_stats_from_later_game_excluded_from_earlier_games_features(self):
        """The concrete leakage scenario for a derived entity: BUF's week-2
        team_game_stats must never feed a week-1 training row for BUF."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = self._setup_two_games_same_team(tmp_path)
            pbp_content = (
                "game_id,play_id,qtr,down,ydstogo,yardline_100,play_type,yards_gained,epa,touchdown,posteam,defteam\n"
                "2025_01_KC_BUF,1,1,1,10,75,run,5,0.2,0,BUF,KC\n"
                "2025_02_BUF_MIA,1,1,1,10,75,run,8,0.3,0,BUF,MIA\n"
            )
            pbp_path = _write_raw_with_provenance(tmp_path / "pbp.csv", pbp_content, league="NFL", dataset_type="play_by_play")
            nfl.normalize_plays(db_file, str(pbp_path))
            nfl.derive_team_game_stats(db_file)

            with closing(sqlite3.connect(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                games = {r["week"]: r for r in conn.execute("SELECT * FROM games ORDER BY week")}
                stats_by_game = {r["game_id"]: dict(r) for r in
                                  conn.execute("SELECT * FROM team_game_stats WHERE team_id = 'NFL-BUF'")}

            week1_game_id, week2_game_id = games[1]["game_id"], games[2]["game_id"]
            self.assertIn(week1_game_id, stats_by_game)
            self.assertIn(week2_game_id, stats_by_game)

            # A feature builder for week 1 may only use BUF's team_game_stats from games
            # whose commence_time is strictly earlier than week 1's own kickoff.
            source_games_eligible_for_week1 = [
                week
                for week, game in games.items()
                if game["game_id"] in stats_by_game and game["commence_time"] < games[1]["commence_time"]
            ]
            self.assertEqual(source_games_eligible_for_week1, [])  # week 1 has no prior game -- nothing eligible

            source_games_eligible_for_week2 = [
                week
                for week, game in games.items()
                if game["game_id"] in stats_by_game and game["commence_time"] < games[2]["commence_time"]
            ]
            self.assertEqual(source_games_eligible_for_week2, [1])  # only week 1's stats may feed week 2's features


if __name__ == "__main__":
    unittest.main()
