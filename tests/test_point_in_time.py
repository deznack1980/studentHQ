"""Point-in-time / leakage-prevention tests for the schema design in
docs/canonical_football_schema.md. These exercise the one primitive that
design depends on -- SportsModel/data_pipeline/point_in_time.py -- with
scenarios grounded in the real ingested data (an exact depth-chart
timestamp, a week-level injury-report cutoff, a postgame stat that must
never leak into its own game).
"""
import unittest

from sportsmodel.data_pipeline.point_in_time import (
    filter_visible_rows,
    is_strictly_before_cutoff,
    is_visible_before_cutoff,
)


class IsVisibleBeforeCutoffTests(unittest.TestCase):
    def test_fact_known_before_kickoff_is_visible(self):
        # depth_charts.dt style exact timestamp, well before kickoff
        self.assertTrue(is_visible_before_cutoff(
            known_at="2026-09-04T12:00:00+00:00", data_cutoff_at="2026-09-07T17:00:00+00:00",
        ))

    def test_fact_known_after_kickoff_is_not_visible(self):
        # e.g. a postgame stat, or an injury update filed after the game started
        self.assertFalse(is_visible_before_cutoff(
            known_at="2026-09-07T20:15:00+00:00", data_cutoff_at="2026-09-07T17:00:00+00:00",
        ))

    def test_boundary_exactly_at_cutoff_is_visible_inclusive(self):
        self.assertTrue(is_visible_before_cutoff(
            known_at="2026-09-07T17:00:00+00:00", data_cutoff_at="2026-09-07T17:00:00+00:00",
        ))

    def test_z_suffix_and_offset_timestamps_compare_correctly(self):
        self.assertTrue(is_visible_before_cutoff(
            known_at="2026-09-07T12:00:00Z", data_cutoff_at="2026-09-07T17:00:00+00:00",
        ))

    def test_mixed_naive_and_aware_timestamps_raise_rather_than_silently_compare(self):
        with self.assertRaises(ValueError):
            is_visible_before_cutoff(
                known_at="2026-09-07T12:00:00", data_cutoff_at="2026-09-07T17:00:00+00:00",
            )


class IsStrictlyBeforeCutoffTests(unittest.TestCase):
    def test_earlier_source_time_is_eligible(self):
        self.assertTrue(is_strictly_before_cutoff(
            "2026-08-31T17:00:00+00:00", "2026-09-07T17:00:00+00:00",
        ))

    def test_exact_boundary_is_not_eligible_strict_unlike_inclusive_variant(self):
        """The core historical-facts rule: same-game (source_time == cutoff)
        must be rejected, unlike is_visible_before_cutoff's inclusive boundary."""
        same = "2026-09-07T17:00:00+00:00"
        self.assertFalse(is_strictly_before_cutoff(same, same))
        self.assertTrue(is_visible_before_cutoff(same, same))  # contrast: inclusive variant accepts it

    def test_later_source_time_is_not_eligible(self):
        self.assertFalse(is_strictly_before_cutoff(
            "2026-09-14T17:00:00+00:00", "2026-09-07T17:00:00+00:00",
        ))

    def test_mixed_naive_and_aware_timestamps_raise(self):
        with self.assertRaises(ValueError):
            is_strictly_before_cutoff("2026-09-07T12:00:00", "2026-09-07T17:00:00+00:00")


class FilterVisibleRowsTests(unittest.TestCase):
    def test_excludes_postgame_stat_from_its_own_game(self):
        """The core leakage scenario: a team's final-game stat line must not
        appear as a feature for the very game it came from."""
        kickoff = "2026-09-07T17:00:00+00:00"
        rows = [
            {"stat": "prior_week_epa", "known_at": "2026-08-31T17:00:00+00:00"},  # a genuinely prior game
            {"stat": "this_game_final_epa", "known_at": "2026-09-07T20:30:00+00:00"},  # postgame, must be dropped
        ]
        visible = filter_visible_rows(rows, known_at_field="known_at", data_cutoff_at=kickoff)
        self.assertEqual([r["stat"] for r in visible], ["prior_week_epa"])

    def test_injury_report_week_start_cutoff_excludes_report_filed_during_game_week_after_kickoff(self):
        """injuries has no exact date, only (season, week); the schema design
        approximates known_at as start-of-week. A report timestamp that (by
        construction of the approximation) falls after that week's kickoff
        must still be excluded -- the approximation must fail closed."""
        kickoff = "2026-09-07T17:00:00+00:00"
        rows = [
            {"player": "A", "known_at": "2026-09-03T00:00:00+00:00"},  # Wed report, before Sunday kickoff
            {"player": "B", "known_at": "2026-09-08T00:00:00+00:00"},  # Monday, after kickoff -- next week's report
        ]
        visible = filter_visible_rows(rows, known_at_field="known_at", data_cutoff_at=kickoff)
        self.assertEqual([r["player"] for r in visible], ["A"])

    def test_row_missing_known_at_field_is_dropped_not_assumed_safe(self):
        rows = [{"stat": "x"}, {"stat": "y", "known_at": None}]
        visible = filter_visible_rows(rows, known_at_field="known_at", data_cutoff_at="2026-09-07T17:00:00+00:00")
        self.assertEqual(visible, [])

    def test_unparseable_timestamp_is_dropped_not_assumed_safe(self):
        rows = [{"stat": "x", "known_at": "not-a-timestamp"}]
        visible = filter_visible_rows(rows, known_at_field="known_at", data_cutoff_at="2026-09-07T17:00:00+00:00")
        self.assertEqual(visible, [])

    def test_empty_input_returns_empty(self):
        self.assertEqual(
            filter_visible_rows([], known_at_field="known_at", data_cutoff_at="2026-09-07T17:00:00+00:00"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
