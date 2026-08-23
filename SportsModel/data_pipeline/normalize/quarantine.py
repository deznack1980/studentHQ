from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class QuarantinedRow:
    entity: str
    league: str
    reason: str
    raw_source_file_id: str
    row_index: int
    row_payload: dict[str, Any]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def quarantine_row(db_file: str, row: QuarantinedRow) -> None:
    """Malformed records are never silently discarded -- they're recorded
    with a reason code and lineage back to the exact raw file/row, per the
    data-architecture requirement that quarantine, not deletion, is how bad
    rows are handled. For bulk normalization, prefer `quarantine_rows_batch`
    (this opens its own connection per call, fine for occasional use, too
    slow for thousands of rows).
    """
    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO quarantine (
                quarantine_id, entity, league, reason, raw_source_file_id,
                row_index, row_payload_json, quarantined_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()), row.entity, row.league, row.reason,
                row.raw_source_file_id, row.row_index,
                json.dumps(row.row_payload, default=str, sort_keys=True),
                _utc_now(),
            ),
        )


def quarantine_rows_batch(db_file: str, rows: list[QuarantinedRow]) -> None:
    if not rows:
        return
    now = _utc_now()
    values = [
        (
            str(uuid.uuid4()), row.entity, row.league, row.reason,
            row.raw_source_file_id, row.row_index,
            json.dumps(row.row_payload, default=str, sort_keys=True), now,
        )
        for row in rows
    ]
    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO quarantine (
                quarantine_id, entity, league, reason, raw_source_file_id,
                row_index, row_payload_json, quarantined_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )


def quarantine_counts(db_file: str) -> dict[str, int]:
    with closing(sqlite3.connect(db_file)) as conn:
        rows = conn.execute(
            "SELECT entity || ':' || reason, COUNT(*) FROM quarantine GROUP BY entity, reason"
        ).fetchall()
    return {key: count for key, count in rows}
