import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sportsmodel.data_pipeline.feature_store import (
    FeatureStoreRow,
    LeakageRejectedError,
    write_feature_store_rows,
)
from sportsmodel.data_pipeline.normalize.schema import apply_normalization_schema


def _row(**overrides) -> FeatureStoreRow:
    defaults = dict(
        feature_set_version="v0", league="NFL", target_game_id="game-1",
        data_cutoff_at="2025-09-14T17:00:00+00:00", feature_name="team_game_stats_present",
        feature_value=True, source_entity="team_game_stats",
        source_known_at="2025-09-07T17:00:00+00:00", eligibility_class="historical",
        transformation_name="raw_availability_flag", transformation_version="v0",
    )
    defaults.update(overrides)
    return FeatureStoreRow(**defaults)


class FeatureStoreWriterTests(unittest.TestCase):
    def setUp(self):
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self._tmp_ctx.name) / "norm.db")
        apply_normalization_schema(self.db_file)

    def tearDown(self):
        self._tmp_ctx.cleanup()

    def test_writes_a_valid_historical_row(self):
        n = write_feature_store_rows(self.db_file, [_row()])
        self.assertEqual(n, 1)
        with closing(sqlite3.connect(self.db_file)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM feature_store").fetchone()[0]
        self.assertEqual(count, 1)

    def test_writes_a_valid_pregame_row(self):
        row = _row(
            feature_name="injury_report_present", source_entity="injuries",
            eligibility_class="pregame", source_known_at="2025-09-14T17:00:00+00:00",  # exactly at cutoff -- inclusive
        )
        n = write_feature_store_rows(self.db_file, [row])
        self.assertEqual(n, 1)

    def test_rejects_same_game_historical_fact_source_known_at_equals_cutoff(self):
        """historical facts require STRICTLY earlier -- exactly-at-cutoff must fail
        (unlike the pregame class, where exactly-at-cutoff is legitimate)."""
        row = _row(source_known_at="2025-09-14T17:00:00+00:00")  # == data_cutoff_at
        with self.assertRaises(LeakageRejectedError):
            write_feature_store_rows(self.db_file, [row])
        with closing(sqlite3.connect(self.db_file)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM feature_store").fetchone()[0]
        self.assertEqual(count, 0)

    def test_rejects_future_source_known_at(self):
        row = _row(source_known_at="2099-01-01T00:00:00+00:00")
        with self.assertRaises(LeakageRejectedError):
            write_feature_store_rows(self.db_file, [row])

    def test_rejects_pregame_fact_published_after_cutoff(self):
        row = _row(
            feature_name="ranking", source_entity="rankings", eligibility_class="pregame",
            source_known_at="2025-09-15T00:00:00+00:00",  # after the cutoff
        )
        with self.assertRaises(LeakageRejectedError):
            write_feature_store_rows(self.db_file, [row])

    def test_batch_is_all_or_nothing_one_leaking_row_rejects_the_whole_batch(self):
        good = _row()
        bad = _row(feature_name="leak", source_known_at="2099-01-01T00:00:00+00:00")
        with self.assertRaises(LeakageRejectedError):
            write_feature_store_rows(self.db_file, [good, bad])
        with closing(sqlite3.connect(self.db_file)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM feature_store").fetchone()[0]
        self.assertEqual(count, 0, "the valid row must not have been written when its batch-mate leaked")

    def test_mixed_naive_and_aware_timestamps_are_rejected_not_crashed_past(self):
        row = _row(source_known_at="2025-09-07T17:00:00")  # naive
        with self.assertRaises(LeakageRejectedError):
            write_feature_store_rows(self.db_file, [row])

    def test_invalid_eligibility_class_is_rejected(self):
        row = _row(eligibility_class="sometime")
        with self.assertRaises(ValueError):
            write_feature_store_rows(self.db_file, [row])

    def test_rerunning_the_same_write_is_idempotent(self):
        write_feature_store_rows(self.db_file, [_row()])
        write_feature_store_rows(self.db_file, [_row()])
        with closing(sqlite3.connect(self.db_file)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM feature_store").fetchone()[0]
        self.assertEqual(count, 1)

    def test_value_type_is_recorded_correctly(self):
        write_feature_store_rows(self.db_file, [
            _row(feature_name="a", feature_value=3.5),
            _row(feature_name="b", feature_value=7),
            _row(feature_name="c", feature_value="text"),
            _row(feature_name="d", feature_value=None),
        ])
        with closing(sqlite3.connect(self.db_file)) as conn:
            rows = dict(conn.execute("SELECT feature_name, feature_value_type FROM feature_store").fetchall())
        self.assertEqual(rows, {"a": "float", "b": "int", "c": "str", "d": "null"})


if __name__ == "__main__":
    unittest.main()
