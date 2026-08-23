from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .point_in_time import is_strictly_before_cutoff, is_visible_before_cutoff

"""Feature-store storage contract (Priority 6): a generic, lineage-preserving
(feature_name, feature_value) table, NOT a set of selected/optimized
predictive variables. Nothing in this module decides which statistics are
predictive -- callers supply arbitrary feature_name/feature_value pairs and
this module's only job is to (a) refuse to store anything that violates
point-in-time eligibility and (b) make every stored value traceable back to
exactly the source record and cutoff that justified it.
"""

VALUE_TYPES = ("float", "int", "str", "bool", "null")
ELIGIBILITY_CLASSES = ("pregame", "historical")


class LeakageRejectedError(ValueError):
    """Raised when a feature row's own source_known_at fails the point-in-time
    guard for its stated eligibility_class -- the write never happens."""


@dataclass(frozen=True)
class FeatureStoreRow:
    feature_set_version: str
    league: str
    target_game_id: str
    data_cutoff_at: str
    feature_name: str
    feature_value: Any
    source_entity: str
    source_known_at: str
    eligibility_class: str  # "pregame" | "historical"
    transformation_name: str
    transformation_version: str
    target_team_id: str | None = None
    opponent_team_id: str | None = None
    source_record_ref: str | None = None

    def _value_type(self) -> str:
        if self.feature_value is None:
            return "null"
        if isinstance(self.feature_value, bool):
            return "bool"
        if isinstance(self.feature_value, int):
            return "int"
        if isinstance(self.feature_value, float):
            return "float"
        return "str"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_eligibility(row: FeatureStoreRow) -> None:
    if row.eligibility_class not in ELIGIBILITY_CLASSES:
        raise ValueError(f"eligibility_class must be one of {ELIGIBILITY_CLASSES}, got {row.eligibility_class!r}")
    try:
        if row.eligibility_class == "historical":
            ok = is_strictly_before_cutoff(row.source_known_at, row.data_cutoff_at)
        else:
            ok = is_visible_before_cutoff(row.source_known_at, row.data_cutoff_at)
    except ValueError as exc:
        raise LeakageRejectedError(
            f"feature {row.feature_name!r} for {row.target_game_id!r}: unusable timestamp comparison ({exc})"
        ) from exc
    if not ok:
        raise LeakageRejectedError(
            f"feature {row.feature_name!r} for {row.target_game_id!r}: source_known_at={row.source_known_at!r} "
            f"is not eligible ({row.eligibility_class}) for data_cutoff_at={row.data_cutoff_at!r}"
        )


def _deterministic_row_id(row: FeatureStoreRow) -> str:
    """Deterministic, not random -- re-writing the identical logical row (e.g.
    re-running the same dataset build) must resolve to the same id and be a
    no-op via ON CONFLICT, which a random uuid per call cannot guarantee.
    NULLable identifying fields (target_team_id, source_record_ref) are
    normalized to an explicit sentinel first, since SQL UNIQUE constraints
    treat NULL as distinct-from-itself and would otherwise let duplicates
    of the identical logical row slip through the earlier UNIQUE constraint.
    """
    parts = (
        row.feature_set_version, row.target_game_id, row.target_team_id or "",
        row.feature_name, row.source_entity, row.source_record_ref or "",
    )
    return hashlib.sha256("::".join(parts).encode("utf-8")).hexdigest()


def write_feature_store_rows(db_file: str, rows: list[FeatureStoreRow]) -> int:
    """Validate every row's point-in-time eligibility before writing any of
    them -- all-or-nothing, fails closed. A single leaking row in a batch
    rejects the whole batch rather than silently writing the safe rows and
    dropping the unsafe one (dropping would hide the bug that produced it).
    """
    for row in rows:
        _validate_eligibility(row)

    now = _utc_now()
    values = [
        (
            _deterministic_row_id(r), r.feature_set_version, r.league, r.target_game_id,
            r.target_team_id, r.opponent_team_id, r.data_cutoff_at, now,
            r.feature_name, None if r.feature_value is None else str(r.feature_value), r._value_type(),
            r.source_entity, r.source_record_ref, r.source_known_at, r.eligibility_class,
            r.transformation_name, r.transformation_version,
        )
        for r in rows
    ]
    # timeout=30: the default 5s busy-timeout is too easily exceeded by an
    # ordinary concurrent reader (e.g. a progress-check query against the
    # same db file mid-run) and was observed crashing a real generation run
    # with "database is locked" instead of just waiting briefly and retrying.
    with closing(sqlite3.connect(db_file, timeout=30)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO feature_store (
                feature_row_id, feature_set_version, league_id, target_game_id,
                target_team_id, opponent_team_id, data_cutoff_at, generated_at,
                feature_name, feature_value, feature_value_type,
                source_entity, source_record_ref, source_known_at, eligibility_class,
                transformation_name, transformation_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(feature_row_id) DO NOTHING
            """,
            values,
        )
    return len(values)
