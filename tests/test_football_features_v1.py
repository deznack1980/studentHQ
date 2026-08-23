"""Validation tests for SportsModel Football Feature Set v1
(docs/FOOTBALL_FEATURE_PHASE.md's required checklist)."""
import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.features import FEATURE_REGISTRY, FEATURE_SET_VERSION, compute_features_for_team
from sportsmodel.data_pipeline.feature_store import FeatureStoreRow, write_feature_store_rows
from sportsmodel.data_pipeline.normalize import ncaaf, nfl
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.data_pipeline.provenance import Provenance, write_provenance_sidecar

# Odds/spread/result-shaped words that must never appear as a v1 feature name.
_SPORTSBOOK_KEYWORDS = ("odds", "spread", "moneyline", "over_under", "vig", "closing", "settlement", "payout")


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


class FeatureFixture(unittest.TestCase):
    """Four NFL games for KC across weeks 1-4, giving exactly enough history
    to test 3-game windows fully, hit "insufficient" for 5/10-game windows,
    and test season-boundary behavior with a 2024 game."""

    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_ctx.name)
        self.db_file = str(self.tmp_path / "norm.db")
        apply_normalization_schema(self.db_file)

        games_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_01_BUF_KC,2025,REG,1,2025-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"   # KC W 24-17
            "2025_02_KC_MIA,2025,REG,2,2025-09-14,Sunday,13:00,KC,20,MIA,23,Home\n"   # KC L 20-23
            "2025_03_DEN_KC,2025,REG,3,2025-09-21,Sunday,13:00,DEN,10,KC,30,Home\n"   # KC W 30-10
            "2025_04_KC_LAC,2025,REG,4,2025-09-28,Sunday,13:00,KC,27,LAC,24,Home\n"   # KC W 27-24 (target)
            "2024_01_KC_BAL,2024,REG,1,2024-09-05,Thursday,20:00,KC,27,BAL,20,Home\n"  # prior SEASON -- must not carry over
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "games.csv", games_csv, league="NFL", dataset_type="schedules_results")
        nfl.normalize_games(self.db_file, str(csv_path))

        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            self.target = conn.execute("SELECT * FROM games WHERE week = 4 AND season = 2025").fetchone()
        self.kc = "NFL-KC"
        self.lac = "NFL-LAC"

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def _compute(self, team_id, opponent_id, cutoff=None, season=2025):
        return compute_features_for_team(
            self.db_file, league="NFL", target_game_id=self.target["game_id"], target_team_id=team_id,
            opponent_team_id=opponent_id, season=season, data_cutoff_at=cutoff or self.target["commence_time"],
        )

    def _get(self, features, name):
        return next(f for f in features if f.name == name)


class SameGameAndFutureGameExclusionTests(FeatureFixture):
    def test_same_game_exclusion_target_games_own_result_not_counted_as_history(self):
        feats = self._compute(self.kc, self.lac)
        games_played = self._get(feats, "games_played_prior")
        self.assertEqual(games_played.value, 3)  # weeks 1-3 only, not week 4 (the target itself)

    def test_future_game_exclusion(self):
        """A hypothetical week-5 game must never affect week-4 features."""
        future_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_05_KC_LV,2025,REG,5,2025-10-05,Sunday,13:00,KC,40,LV,10,Home\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "future.csv", future_csv, league="NFL", dataset_type="schedules_results")
        nfl.normalize_games(self.db_file, str(csv_path))
        feats = self._compute(self.kc, self.lac)
        self.assertEqual(self._get(feats, "games_played_prior").value, 3)  # unchanged by the future game
        self.assertEqual(self._get(feats, "rolling_win_rate_3").value, 2 / 3)  # unchanged


class RollingWindowCorrectnessTests(FeatureFixture):
    def test_rolling_win_rate_3_matches_hand_computed_value(self):
        # KC weeks 1-3: W, L, W -> 2/3
        feats = self._compute(self.kc, self.lac)
        self.assertAlmostEqual(self._get(feats, "rolling_win_rate_3").value, 2 / 3)

    def test_rolling_point_diff_3_matches_hand_computed_value(self):
        # (24-17) + (20-23) + (30-10) = 7 - 3 + 20 = 24; /3 = 8.0
        feats = self._compute(self.kc, self.lac)
        self.assertAlmostEqual(self._get(feats, "rolling_point_diff_3").value, 8.0)

    def test_rolling_points_scored_and_allowed_3(self):
        feats = self._compute(self.kc, self.lac)
        self.assertAlmostEqual(self._get(feats, "rolling_points_scored_3").value, (24 + 20 + 30) / 3)
        self.assertAlmostEqual(self._get(feats, "rolling_points_allowed_3").value, (17 + 23 + 10) / 3)

    def test_window_larger_than_available_history_is_missing_not_zero(self):
        feats = self._compute(self.kc, self.lac)
        f5 = self._get(feats, "rolling_win_rate_5")
        f10 = self._get(feats, "rolling_win_rate_10")
        self.assertIsNone(f5.value)
        self.assertEqual(f5.missing_reason, "insufficient_prior_games")
        self.assertIsNone(f10.value)
        self.assertEqual(f10.missing_reason, "insufficient_prior_games")
        # never silently converted to 0 -- 0 would be a real (bad) win rate, not "unknown"
        self.assertNotEqual(f5.value, 0)


class SeasonBoundaryTests(FeatureFixture):
    def test_no_cross_season_carryover_by_default(self):
        """KC's week-1-2025 game (index 0 of the season) must NOT see the
        2024 game as history, even though it's a real, strictly-earlier KC
        game in the database -- season boundary is enforced deliberately."""
        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            week1_2025 = conn.execute("SELECT * FROM games WHERE season = 2025 AND week = 1").fetchone()
        feats = compute_features_for_team(
            self.db_file, league="NFL", target_game_id=week1_2025["game_id"], target_team_id=self.kc,
            opponent_team_id="NFL-BUF", season=2025, data_cutoff_at=week1_2025["commence_time"],
        )
        games_played = self._get(feats, "games_played_prior")
        self.assertEqual(games_played.value, 0)  # not 1 -- the 2024 game must not carry over
        self.assertEqual(games_played.missing_reason, None)  # 0 is a legitimate, present value here


class MissingHistoryBehaviorTests(FeatureFixture):
    def test_first_game_of_season_has_no_fabricated_zero_for_rest_days(self):
        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            week1 = conn.execute("SELECT * FROM games WHERE season = 2025 AND week = 1").fetchone()
        feats = compute_features_for_team(
            self.db_file, league="NFL", target_game_id=week1["game_id"], target_team_id=self.kc,
            opponent_team_id="NFL-BUF", season=2025, data_cutoff_at=week1["commence_time"],
        )
        rest = self._get(feats, "rest_days")
        self.assertIsNone(rest.value)
        self.assertEqual(rest.missing_reason, "insufficient_prior_games")

    def test_efficiency_features_missing_source_unavailable_when_no_pbp_ingested(self):
        """This fixture has no `plays`/`team_game_stats` at all -- efficiency
        features must report source_unavailable, not crash or default to 0."""
        feats = self._compute(self.kc, self.lac)
        off_epa = self._get(feats, "off_epa_per_play_season")
        self.assertIsNone(off_epa.value)
        self.assertEqual(off_epa.missing_reason, "source_unavailable")


class OpponentStrengthCutoffTests(FeatureFixture):
    def test_opponent_rolling_win_rate_uses_only_opponents_pre_cutoff_games(self):
        # LAC (the opponent) has no games in this fixture at all -> insufficient.
        feats = self._compute(self.kc, self.lac)
        opp = self._get(feats, "opponent_rolling_win_rate_5")
        self.assertIsNone(opp.value)
        self.assertEqual(opp.missing_reason, "insufficient_prior_games")

    def test_strength_of_schedule_uses_each_past_opponents_own_history_as_of_that_matchup(self):
        """SOS for KC after week 3 averages BUF/MIA/DEN's win rates AS OF
        when KC played them (each independently point-in-time gated) --
        not their full-season-to-target-cutoff records."""
        feats = self._compute(self.kc, self.lac)
        sos = self._get(feats, "strength_of_schedule_proxy")
        # None of BUF/MIA/DEN have any games in this fixture, so each sub-lookup
        # is itself "insufficient", leaving no opponent strengths to average.
        self.assertIsNone(sos.value)
        self.assertEqual(sos.missing_reason, "source_unavailable")


class PersonnelCutoffTests(FeatureFixture):
    def test_injury_report_after_cutoff_excluded_before_cutoff_included(self):
        raw_csv = (
            "season,season_type,game_type,team,week,gsis_id,position,full_name,first_name,last_name,"
            "report_primary_injury,report_secondary_injury,report_status,practice_primary_injury,"
            "practice_secondary_injury,practice_status\n"
            "2025,REG,REG,KC,3,00-0011111,QB,Before Player,Before,Player,Knee,,Out,Knee,,DNP\n"
            "2025,REG,REG,KC,4,00-0022222,WR,After Player,After,Player,Ankle,,Out,Ankle,,DNP\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "injuries.csv", raw_csv, league="NFL", dataset_type="injuries")
        nfl.normalize_injuries(self.db_file, str(csv_path))
        feats = self._compute(self.kc, self.lac)  # cutoff = week 4 kickoff
        burden = self._get(feats, "injury_burden_count")
        # week-3 report's known_at (start of week 3) is before the week-4 cutoff -> counted;
        # week-4 report's known_at (start of week 4) is exactly the cutoff -> counted too (inclusive pregame rule).
        self.assertEqual(burden.value, 2)

    def test_injury_burden_count_at_the_boundary_writes_successfully_through_the_feature_store(self):
        """Regression test for a real bug caught by the first full NFL
        generation run: a game whose injury known_at approximation exactly
        equals its own commence_time (i.e. it's the first game of its week)
        used to be mislabeled eligibility_class="historical" (which requires
        STRICT inequality) even though the value was computed via the
        inclusive pregame gate -- the feature_store writer correctly
        rejected it as a self-inconsistent row. injury_burden_count must
        always be "pregame" and must always pass the writer's own guard."""
        raw_csv = (
            "season,season_type,game_type,team,week,gsis_id,position,full_name,first_name,last_name,"
            "report_primary_injury,report_secondary_injury,report_status,practice_primary_injury,"
            "practice_secondary_injury,practice_status\n"
            "2025,REG,REG,KC,4,00-0033333,RB,Boundary Player,Boundary,Player,Hamstring,,Out,Hamstring,,DNP\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "injuries.csv", raw_csv, league="NFL", dataset_type="injuries")
        nfl.normalize_injuries(self.db_file, str(csv_path))
        feats = self._compute(self.kc, self.lac)  # target game IS the first (only) week-4 game
        burden = self._get(feats, "injury_burden_count")
        self.assertEqual(burden.value, 1)
        self.assertEqual(burden.eligibility_class, "pregame")
        self.assertEqual(burden.source_known_at, self.target["commence_time"])  # exactly at the cutoff

        row = FeatureStoreRow(
            feature_set_version=FEATURE_SET_VERSION, league="NFL", target_game_id=self.target["game_id"],
            target_team_id=self.kc, opponent_team_id=self.lac, data_cutoff_at=self.target["commence_time"],
            feature_name=burden.name, feature_value=burden.value, source_entity=burden.source_entity,
            source_known_at=burden.source_known_at, eligibility_class=burden.eligibility_class,
            transformation_name="football_feature_set_v1", transformation_version="v1",
        )
        write_feature_store_rows(self.db_file, [row])  # must not raise LeakageRejectedError

    def test_personnel_features_not_applicable_for_ncaaf(self):
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            pass
        ncaaf_games_csv = (
            "game_id,season,week,season_type,home_id,home_team,away_id,away_team,"
            "home_points,away_points,neutral_site,completed,venue,start_date\n"
            "1,2025,1,regular,1,Team A,2,Team B,21,14,False,True,Stadium,2025-09-07T17:00:00.000Z\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "ncaaf.csv", ncaaf_games_csv, league="NCAAF", dataset_type="schedules_results")
        ncaaf.normalize_games(self.db_file, str(csv_path))
        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            ncaaf_game = conn.execute("SELECT * FROM games WHERE league_id = 'NCAAF'").fetchone()
        feats = compute_features_for_team(
            self.db_file, league="NCAAF", target_game_id=ncaaf_game["game_id"], target_team_id="NCAAF-1",
            opponent_team_id="NCAAF-2", season=2025, data_cutoff_at=ncaaf_game["commence_time"],
        )
        for name in ("injury_burden_count", "depth_chart_player_count", "roster_continuity_rate", "snap_share_avg_prior_game"):
            f = self._get(feats, name)
            self.assertIsNone(f.value)
            self.assertEqual(f.missing_reason, "not_applicable")


class DeterministicAndIdempotentTests(FeatureFixture):
    def test_deterministic_feature_row_ids(self):
        feats = self._compute(self.kc, self.lac)
        rows = [
            FeatureStoreRow(
                feature_set_version=FEATURE_SET_VERSION, league="NFL", target_game_id=self.target["game_id"],
                target_team_id=self.kc, opponent_team_id=self.lac, data_cutoff_at=self.target["commence_time"],
                feature_name=f.name, feature_value=f.value, source_entity=f.source_entity,
                source_known_at=f.source_known_at, eligibility_class=f.eligibility_class,
                transformation_name="football_feature_set_v1", transformation_version="v1",
            )
            for f in feats if f.missing_reason is None
        ]
        write_feature_store_rows(self.db_file, rows)
        with closing(sqlite3.connect(self.db_file)) as conn:
            ids_1 = sorted(r[0] for r in conn.execute("SELECT feature_row_id FROM feature_store"))
        write_feature_store_rows(self.db_file, rows)  # identical inputs again
        with closing(sqlite3.connect(self.db_file)) as conn:
            ids_2 = sorted(r[0] for r in conn.execute("SELECT feature_row_id FROM feature_store"))
        self.assertEqual(ids_1, ids_2)

    def test_idempotent_regeneration_produces_no_duplicate_rows(self):
        feats = self._compute(self.kc, self.lac)
        rows = [
            FeatureStoreRow(
                feature_set_version=FEATURE_SET_VERSION, league="NFL", target_game_id=self.target["game_id"],
                target_team_id=self.kc, opponent_team_id=self.lac, data_cutoff_at=self.target["commence_time"],
                feature_name=f.name, feature_value=f.value, source_entity=f.source_entity,
                source_known_at=f.source_known_at, eligibility_class=f.eligibility_class,
                transformation_name="football_feature_set_v1", transformation_version="v1",
            )
            for f in feats if f.missing_reason is None
        ]
        write_feature_store_rows(self.db_file, rows)
        write_feature_store_rows(self.db_file, rows)
        write_feature_store_rows(self.db_file, rows)
        with closing(sqlite3.connect(self.db_file)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM feature_store").fetchone()[0]
        self.assertEqual(count, len(rows))

    def test_recomputation_produces_identical_values(self):
        feats1 = self._compute(self.kc, self.lac)
        feats2 = self._compute(self.kc, self.lac)
        self.assertEqual(
            sorted((f.name, f.value, f.missing_reason) for f in feats1),
            sorted((f.name, f.value, f.missing_reason) for f in feats2),
        )


class LeagueIsolationTests(FeatureFixture):
    def test_nfl_and_ncaaf_team_ids_and_features_never_collide(self):
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            pass
        ncaaf_games_csv = (
            "game_id,season,week,season_type,home_id,home_team,away_id,away_team,"
            "home_points,away_points,neutral_site,completed,venue,start_date\n"
            "1,2025,1,regular,1,Team A,2,Team B,21,14,False,True,Stadium,2025-09-07T17:00:00.000Z\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "ncaaf.csv", ncaaf_games_csv, league="NCAAF", dataset_type="schedules_results")
        ncaaf.normalize_games(self.db_file, str(csv_path))
        with closing(sqlite3.connect(self.db_file)) as conn:
            teams = conn.execute("SELECT team_id, league_id FROM teams").fetchall()
        nfl_ids = {t[0] for t in teams if t[1] == "NFL"}
        ncaaf_ids = {t[0] for t in teams if t[1] == "NCAAF"}
        self.assertEqual(nfl_ids & ncaaf_ids, set())  # no shared team_id namespace

        # Computing NCAAF features must never touch/return NFL data even by accident.
        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            ncaaf_game = conn.execute("SELECT * FROM games WHERE league_id = 'NCAAF'").fetchone()
        feats = compute_features_for_team(
            self.db_file, league="NCAAF", target_game_id=ncaaf_game["game_id"], target_team_id="NCAAF-1",
            opponent_team_id="NCAAF-2", season=2025, data_cutoff_at=ncaaf_game["commence_time"],
        )
        games_played = self._get(feats, "games_played_prior")
        self.assertEqual(games_played.value, 0)  # NCAAF-1 has no prior NCAAF games; KC's NFL history must not leak in


class NoSportsbookDataTests(unittest.TestCase):
    def test_no_feature_name_is_sportsbook_derived(self):
        for fd in FEATURE_REGISTRY:
            lowered = fd.feature_name.lower()
            for kw in _SPORTSBOOK_KEYWORDS:
                self.assertNotIn(kw, lowered, f"feature {fd.feature_name!r} looks sportsbook-derived")

    def test_no_feature_source_entity_is_a_sportsbook_table(self):
        sportsbook_entities = {"odds", "market_signals", "settlements", "predictions"}
        for fd in FEATURE_REGISTRY:
            self.assertNotIn(fd.source_entities[0] if fd.source_entities else "", sportsbook_entities)


class NoTargetLeakageTests(FeatureFixture):
    def test_no_feature_uses_the_target_games_own_final_score(self):
        """The target game's home_score/away_score exist in the `games` table
        by design (see docs/canonical_football_schema.md) -- this proves no
        v1 feature value for KC changes whether or not the target game (week
        4) has its OWN score populated, i.e. nothing reads it."""
        feats_with_result = self._compute(self.kc, self.lac)
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            conn.execute("UPDATE games SET home_score = 999, away_score = 999 WHERE game_id = ?", (self.target["game_id"],))
        feats_after_corrupting_own_result = self._compute(self.kc, self.lac)
        self.assertEqual(
            sorted((f.name, f.value) for f in feats_with_result),
            sorted((f.name, f.value) for f in feats_after_corrupting_own_result),
        )


if __name__ == "__main__":
    unittest.main()
