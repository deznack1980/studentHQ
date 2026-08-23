"""Adversarial leakage tests for the pregame dataset builder (Priority 8 of
docs/FEATURE_ENGINEERING_GATE.md) plus reproducibility/idempotency (Priority 9).

Every test sets up a small, fully-controlled normalized db (two NFL teams,
two games -- an earlier "week 1" and the "target" week-2 game) so each
adversarial scenario can be constructed precisely, rather than depending on
real ingested data where the exact timestamps aren't under test control.
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.normalize import nfl
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema
from sportsmodel.data_pipeline.pregame_builder import UnknownGameError, build_pregame_snapshot
from sportsmodel.data_pipeline.provenance import Provenance, write_provenance_sidecar

WEEK1_COMMENCE = "2025-09-07T17:00:00+00:00"
WEEK2_COMMENCE = "2025-09-14T17:00:00+00:00"  # the target game's cutoff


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


class PregameBuilderFixture(unittest.TestCase):
    """Two NFL games: 2025 week 1 (BUF @ KC) and week 2 (KC @ MIA, the
    target). KC's week-1 game is the "prior game" for KC's history."""

    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_ctx.name)
        self.db_file = str(self.tmp_path / "norm.db")
        apply_normalization_schema(self.db_file)

        games_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_01_BUF_KC,2025,REG,1,2025-09-07,Sunday,13:00,BUF,17,KC,24,Home\n"
            "2025_02_KC_MIA,2025,REG,2,2025-09-14,Sunday,13:00,KC,20,MIA,23,Home\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "games.csv", games_csv, league="NFL", dataset_type="schedules_results")
        nfl.normalize_games(self.db_file, str(csv_path))

        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            self.week1 = conn.execute("SELECT * FROM games WHERE week = 1").fetchone()
            self.target = conn.execute("SELECT * FROM games WHERE week = 2").fetchone()
        self.assertEqual(self.target["commence_time"], WEEK2_COMMENCE)
        self.assertEqual(self.week1["commence_time"], WEEK1_COMMENCE)
        self.kc_team_id = "NFL-KC"

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def _insert(self, sql: str, params: tuple) -> None:
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            conn.execute(sql, params)

    def _snapshot(self, data_cutoff_at: str | None = None):
        return build_pregame_snapshot(
            self.db_file, league="NFL", target_game_id=self.target["game_id"], data_cutoff_at=data_cutoff_at,
        )


class SameGamePostgameLeakageTests(PregameBuilderFixture):
    """Scenarios 1-4: same-game postgame facts must never appear."""

    def test_1_same_game_final_score_never_used_as_pregame_input(self):
        # The target game's own home_score/away_score exist on the games row itself
        # (by design, per docs/canonical_football_schema.md) -- the builder must never
        # surface the TARGET game as one of its own historical facts.
        snap = self._snapshot()
        self.assertNotIn(self.target["game_id"], {f.game_id for f in snap.historical_facts})

    def test_2_same_game_play_by_play_rejected(self):
        self._insert(
            "INSERT INTO plays (play_id, league_id, game_id, offense_team_id, defense_team_id, "
            "quarter, down, distance, yard_line, play_type, yards_gained, epa, is_scoring_play, "
            "raw_source_file_id, raw_row_ref, normalized_at) VALUES (?, 'NFL', ?, ?, 'NFL-MIA', "
            "1, 1, 10, 75, 'run', 5, 0.1, 0, 'src', '1', '2026-01-01T00:00:00+00:00')",
            ("leak-play-1", self.target["game_id"], self.kc_team_id),
        )
        snap = self._snapshot()
        self.assertNotIn(self.target["game_id"], {f.game_id for f in snap.historical_facts if f.entity == "plays"})

    def test_3_same_game_team_and_player_game_stats_rejected(self):
        self._insert(
            "INSERT INTO team_game_stats (team_game_stat_id, league_id, game_id, team_id, is_home, "
            "total_plays, total_yards, epa_per_play, derived_from, computed_at) VALUES "
            "('leak-tgs-1', 'NFL', ?, ?, 0, 60, 350, 0.05, 'plays', '2026-01-01T00:00:00+00:00')",
            (self.target["game_id"], self.kc_team_id),
        )
        self._insert(
            "INSERT INTO player_game_stats (player_game_stat_id, league_id, game_id, player_id, team_id, "
            "passing_yards, rushing_yards, receiving_yards, passing_tds, rushing_tds, receiving_tds, "
            "raw_source_file_id, normalized_at) VALUES ('leak-pgs-1', 'NFL', ?, 'NFL-p1', ?, "
            "300, 0, 0, 2, 0, 0, 'src', '2026-01-01T00:00:00+00:00')",
            (self.target["game_id"], self.kc_team_id),
        )
        snap = self._snapshot()
        entities_with_target = {
            f.entity for f in snap.historical_facts if f.game_id == self.target["game_id"]
        }
        self.assertEqual(entities_with_target, set())

    def test_4_same_game_snap_counts_rejected(self):
        self._insert(
            "INSERT INTO snap_counts (snap_count_id, league_id, game_id, player_id, team_id, "
            "offense_snaps, offense_pct, defense_snaps, defense_pct, st_snaps, st_pct, "
            "raw_source_file_id, normalized_at) VALUES ('leak-sc-1', 'NFL', ?, 'NFL-PFR-p1', ?, "
            "65, 0.9, 0, 0, 5, 0.1, 'src', '2026-01-01T00:00:00+00:00')",
            (self.target["game_id"], self.kc_team_id),
        )
        snap = self._snapshot()
        self.assertNotIn(self.target["game_id"], {f.game_id for f in snap.historical_facts if f.entity == "snap_counts"})


class FutureGameLeakageTests(PregameBuilderFixture):
    def test_5_future_game_records_rejected(self):
        """A hypothetical week-3 game (after the target's cutoff) must never
        contribute historical facts to the target game."""
        future_csv = (
            "game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,location\n"
            "2025_03_KC_DEN,2025,REG,3,2025-09-21,Sunday,13:00,KC,30,DEN,10,Home\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "future_games.csv", future_csv, league="NFL", dataset_type="schedules_results")
        nfl.normalize_games(self.db_file, str(csv_path))
        with closing(sqlite3.connect(self.db_file)) as conn:
            future_game_id = conn.execute("SELECT game_id FROM games WHERE week = 3").fetchone()[0]
        self._insert(
            "INSERT INTO team_game_stats (team_game_stat_id, league_id, game_id, team_id, is_home, "
            "total_plays, total_yards, epa_per_play, derived_from, computed_at) VALUES "
            "('future-tgs-1', 'NFL', ?, ?, 0, 60, 400, 0.2, 'plays', '2026-01-01T00:00:00+00:00')",
            (future_game_id, self.kc_team_id),
        )
        snap = self._snapshot()
        self.assertNotIn(future_game_id, {f.game_id for f in snap.historical_facts})


class PregameFactCutoffTests(PregameBuilderFixture):
    """Scenarios 6-9: pregame facts (rankings/injuries/depth_charts/rosters)
    published/observed after the cutoff must be rejected; before it, accepted."""

    def test_6_ranking_published_after_cutoff_rejected_before_accepted(self):
        self._insert(
            "INSERT INTO rankings (ranking_id, league_id, poll_name, season, week, team_id, rank, "
            "published_at, known_at_is_approximated, raw_source_file_id, normalized_at) VALUES "
            "('rank-before', 'NFL', 'Power', 2025, 1, ?, 5, ?, 0, 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id, WEEK1_COMMENCE),
        )
        self._insert(
            "INSERT INTO rankings (ranking_id, league_id, poll_name, season, week, team_id, rank, "
            "published_at, known_at_is_approximated, raw_source_file_id, normalized_at) VALUES "
            "('rank-after', 'NFL', 'Power', 2025, 2, ?, 3, '2025-09-14T18:00:00+00:00', 0, 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        snap = self._snapshot()
        ids = {f.record_id for f in snap.pregame_facts if f.entity == "rankings"}
        self.assertIn("rank-before", ids)
        self.assertNotIn("rank-after", ids)

    def test_7_injury_update_after_cutoff_rejected_before_accepted(self):
        self._insert(
            "INSERT INTO injuries (injury_report_id, league_id, player_id, team_id, season, week, game_type, "
            "report_status, practice_status, known_at, known_at_is_approximated, approximation_method, "
            "raw_source_file_id, normalized_at) VALUES ('inj-before', 'NFL', 'NFL-p1', ?, 2025, 1, 'REG', "
            "'Questionable', 'Limited', ?, 0, 'exact', 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id, WEEK1_COMMENCE),
        )
        self._insert(
            "INSERT INTO injuries (injury_report_id, league_id, player_id, team_id, season, week, game_type, "
            "report_status, practice_status, known_at, known_at_is_approximated, approximation_method, "
            "raw_source_file_id, normalized_at) VALUES ('inj-after', 'NFL', 'NFL-p2', ?, 2025, 2, 'REG', "
            "'Out', 'DNP', '2025-09-14T20:00:00+00:00', 0, 'exact', 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        snap = self._snapshot()
        ids = {f.record_id for f in snap.pregame_facts if f.entity == "injuries"}
        self.assertIn("inj-before", ids)
        self.assertNotIn("inj-after", ids)

    def test_8_depth_chart_update_after_cutoff_rejected_before_accepted(self):
        self._insert(
            "INSERT INTO depth_charts (depth_chart_entry_id, league_id, team_id, player_id, position_group, "
            "position_slot, depth_rank, known_at, known_at_is_approximated, raw_source_file_id, normalized_at) "
            "VALUES ('dc-before', 'NFL', ?, 'NFL-p1', 'QB', 'QB', 1, ?, 0, 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id, WEEK1_COMMENCE),
        )
        self._insert(
            "INSERT INTO depth_charts (depth_chart_entry_id, league_id, team_id, player_id, position_group, "
            "position_slot, depth_rank, known_at, known_at_is_approximated, raw_source_file_id, normalized_at) "
            "VALUES ('dc-after', 'NFL', ?, 'NFL-p1', 'QB', 'QB', 1, '2025-09-14T19:00:00+00:00', 0, 'src', "
            "'2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        snap = self._snapshot()
        ids = {f.record_id for f in snap.pregame_facts if f.entity == "depth_charts"}
        self.assertIn("dc-before", ids)
        self.assertNotIn("dc-after", ids)

    def test_9_roster_observation_after_cutoff_rejected_before_accepted(self):
        self._insert(
            "INSERT INTO rosters (roster_entry_id, league_id, player_id, team_id, season, week, status, "
            "jersey_number, depth_chart_position, raw_source_file_id, normalized_at) VALUES "
            "('roster-week1', 'NFL', 'NFL-p1', ?, 2025, 1, 'ACT', '15', 'QB', 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        self._insert(
            "INSERT INTO rosters (roster_entry_id, league_id, player_id, team_id, season, week, status, "
            "jersey_number, depth_chart_position, raw_source_file_id, normalized_at) VALUES "
            "('roster-week2', 'NFL', 'NFL-p2', ?, 2025, 2, 'ACT', '16', 'WR', 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        # week-2 roster is observed at week 2's own kickoff -- at the target game's
        # own cutoff that's inclusive-visible; a strictly-earlier cutoff must reject it.
        snap_at_target = self._snapshot()
        ids_at_target = {f.record_id for f in snap_at_target.pregame_facts if f.entity == "rosters"}
        self.assertIn("roster-week1", ids_at_target)
        self.assertIn("roster-week2", ids_at_target)  # known at exactly the cutoff -- inclusive, legitimate

        snap_before_week2 = self._snapshot(data_cutoff_at="2025-09-10T00:00:00+00:00")
        ids_before = {f.record_id for f in snap_before_week2.pregame_facts if f.entity == "rosters"}
        self.assertIn("roster-week1", ids_before)
        self.assertNotIn("roster-week2", ids_before)


class MissingAmbiguousKnownAtTests(PregameBuilderFixture):
    def test_10_pregame_fact_with_unresolvable_known_at_is_quarantined_and_excluded(self):
        """The schema enforces known_at NOT NULL on injuries -- by design, a
        row lacking a determinable known_at is never allowed to reach the
        table at all; it's quarantined at normalization time instead (fail
        closed happens one layer earlier than the builder). This exercises
        that real pathway end to end rather than hand-inserting a row the
        schema itself would reject.
        """
        # Week 99 has no corresponding game, so normalize_injuries cannot anchor
        # a known_at for it -- ambiguous knowability, must be quarantined.
        raw_csv = (
            "season,season_type,game_type,team,week,gsis_id,position,full_name,first_name,last_name,"
            "report_primary_injury,report_secondary_injury,report_status,practice_primary_injury,"
            "practice_secondary_injury,practice_status\n"
            "2025,REG,REG,KC,99,00-0099999,QB,Test Player,Test,Player,Knee,,Out,Knee,,DNP\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "injuries.csv", raw_csv, league="NFL", dataset_type="injuries")
        summary = nfl.normalize_injuries(self.db_file, str(csv_path))
        self.assertEqual(summary.rows_normalized, 0)
        self.assertEqual(summary.rows_quarantined, 1)
        with closing(sqlite3.connect(self.db_file)) as conn:
            reason = conn.execute("SELECT reason FROM quarantine WHERE entity = 'injuries'").fetchone()[0]
        self.assertEqual(reason, "no_games_found_for_week_to_anchor_known_at")

        snap = self._snapshot()
        self.assertEqual([f for f in snap.pregame_facts if f.entity == "injuries"], [])

    def test_10b_ncaaf_rosters_excluded_entirely_no_known_at_source(self):
        """NCAAF rosters have no per-week signal to anchor a known_at at all
        (season-level only) -- the whole entity is documented as excluded,
        not silently included with a guessed timestamp."""
        games_csv = (
            "game_id,season,week,season_type,home_id,home_team,away_id,away_team,"
            "home_points,away_points,neutral_site,completed,venue,start_date\n"
            "999,2025,1,regular,1,Team A,2,Team B,21,14,False,True,Stadium,2025-09-07T17:00:00.000Z\n"
        )
        csv_path = _write_raw_with_provenance(self.tmp_path / "ncaaf_games.csv", games_csv, league="NCAAF", dataset_type="schedules_results")
        from sportsmodel.data_pipeline.normalize import ncaaf
        ncaaf.normalize_games(self.db_file, str(csv_path))
        with closing(sqlite3.connect(self.db_file)) as conn:
            ncaaf_game_id = conn.execute("SELECT game_id FROM games WHERE league_id = 'NCAAF'").fetchone()[0]
        snap = build_pregame_snapshot(self.db_file, league="NCAAF", target_game_id=ncaaf_game_id)
        self.assertTrue(any("rosters" in e for e in snap.excluded_entities))
        self.assertEqual([f for f in snap.pregame_facts if f.entity == "rosters"], [])


class TimestampSafetyTests(PregameBuilderFixture):
    def test_11_mixed_naive_and_aware_timestamps_do_not_silently_compare(self):
        """A naive known_at must never be silently treated as comparable to
        the (always timezone-aware) cutoff -- the row is excluded, not
        crashed past or coerced."""
        self._insert(
            "INSERT INTO injuries (injury_report_id, league_id, player_id, team_id, season, week, game_type, "
            "report_status, practice_status, known_at, known_at_is_approximated, approximation_method, "
            "raw_source_file_id, normalized_at) VALUES ('inj-naive', 'NFL', 'NFL-p4', ?, 2025, 1, 'REG', "
            "'Out', 'DNP', '2025-09-07T17:00:00', 0, NULL, 'src', '2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        # Must not raise -- the pregame-facts loop catches the ValueError from
        # point_in_time and simply excludes the row (fails closed, not fails crashed).
        snap = self._snapshot()
        self.assertNotIn("inj-naive", {f.record_id for f in snap.pregame_facts if f.entity == "injuries"})


class CrossLeagueCollisionTests(PregameBuilderFixture):
    def test_12_cross_league_game_id_collision_is_structurally_impossible(self):
        """Even if an NCAAF game shared every input field with an NFL game,
        the league-qualified id prefix keeps them distinct -- and the builder
        must resolve strictly within the requested league."""
        from sportsmodel.data_pipeline.normalize.identity import build_canonical_game_id
        nfl_id = build_canonical_game_id("NFL", 2025, 2, "X", "Y", WEEK2_COMMENCE)
        ncaaf_id = build_canonical_game_id("NCAAF", 2025, 2, "X", "Y", WEEK2_COMMENCE)
        self.assertNotEqual(nfl_id, ncaaf_id)
        with self.assertRaises(UnknownGameError):
            build_pregame_snapshot(self.db_file, league="NCAAF", target_game_id=self.target["game_id"])


class LegitimatePriorGameAcceptanceTests(PregameBuilderFixture):
    """The positive case: prior-game facts and pre-cutoff reports genuinely
    ARE accepted -- a leakage-safe builder that rejects everything would be
    useless, not safe."""

    def test_prior_game_team_and_player_stats_and_snap_counts_are_accepted(self):
        self._insert(
            "INSERT INTO team_game_stats (team_game_stat_id, league_id, game_id, team_id, is_home, "
            "total_plays, total_yards, epa_per_play, derived_from, computed_at) VALUES "
            "('ok-tgs-1', 'NFL', ?, ?, 1, 65, 380, 0.12, 'plays', '2026-01-01T00:00:00+00:00')",
            (self.week1["game_id"], self.kc_team_id),
        )
        self._insert(
            "INSERT INTO snap_counts (snap_count_id, league_id, game_id, player_id, team_id, "
            "offense_snaps, offense_pct, defense_snaps, defense_pct, st_snaps, st_pct, "
            "raw_source_file_id, normalized_at) VALUES ('ok-sc-1', 'NFL', ?, 'NFL-PFR-p9', ?, "
            "60, 0.85, 0, 0, 8, 0.15, 'src', '2026-01-01T00:00:00+00:00')",
            (self.week1["game_id"], self.kc_team_id),
        )
        snap = self._snapshot()
        self.assertIn(self.week1["game_id"], {f.game_id for f in snap.historical_facts if f.entity == "team_game_stats"})
        self.assertIn(self.week1["game_id"], {f.game_id for f in snap.historical_facts if f.entity == "snap_counts"})

    def test_pre_cutoff_injury_and_depth_chart_reports_are_accepted(self):
        self._insert(
            "INSERT INTO injuries (injury_report_id, league_id, player_id, team_id, season, week, game_type, "
            "report_status, practice_status, known_at, known_at_is_approximated, approximation_method, "
            "raw_source_file_id, normalized_at) VALUES ('ok-inj-1', 'NFL', 'NFL-p5', ?, 2025, 2, 'REG', "
            "'Questionable', 'Limited', '2025-09-11T00:00:00+00:00', 1, 'start_of_week', 'src', "
            "'2026-01-01T00:00:00+00:00')",
            (self.kc_team_id,),
        )
        snap = self._snapshot()
        self.assertIn("ok-inj-1", {f.record_id for f in snap.pregame_facts if f.entity == "injuries"})


class ReproducibilityAndIdempotencyTests(PregameBuilderFixture):
    """Priority 9: same inputs -> same logical output; the builder never
    mutates raw/normalized data (read-only)."""

    def test_building_the_same_snapshot_twice_yields_identical_logical_content(self):
        self._insert(
            "INSERT INTO team_game_stats (team_game_stat_id, league_id, game_id, team_id, is_home, "
            "total_plays, total_yards, epa_per_play, derived_from, computed_at) VALUES "
            "('idem-tgs-1', 'NFL', ?, ?, 1, 65, 380, 0.12, 'plays', '2026-01-01T00:00:00+00:00')",
            (self.week1["game_id"], self.kc_team_id),
        )
        snap1 = self._snapshot()
        snap2 = self._snapshot()
        self.assertEqual(snap1.data_cutoff_at, snap2.data_cutoff_at)
        self.assertEqual(
            sorted((f.entity, f.game_id) for f in snap1.historical_facts),
            sorted((f.entity, f.game_id) for f in snap2.historical_facts),
        )
        self.assertEqual(
            sorted((f.entity, f.record_id) for f in snap1.pregame_facts),
            sorted((f.entity, f.record_id) for f in snap2.pregame_facts),
        )

    def test_building_a_snapshot_does_not_mutate_the_database(self):
        with closing(sqlite3.connect(self.db_file)) as conn:
            before = {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("games", "teams", "plays", "team_game_stats", "injuries", "depth_charts", "rosters", "rankings")
            }
        self._snapshot()
        self._snapshot()
        with closing(sqlite3.connect(self.db_file)) as conn:
            after = {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in before
            }
        self.assertEqual(before, after)

    def test_unknown_game_raises_rather_than_returning_empty_snapshot(self):
        with self.assertRaises(UnknownGameError):
            build_pregame_snapshot(self.db_file, league="NFL", target_game_id="does-not-exist")


if __name__ == "__main__":
    unittest.main()
