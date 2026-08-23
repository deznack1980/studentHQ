from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ..provenance import read_provenance_sidecar


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def register_raw_source_file(db_file: str, raw_file_path: str | Path) -> str:
    """Read the immutable raw file's provenance sidecar and register it into
    raw_source_files, returning its id. Idempotent: registering the same raw
    file twice returns the same id without duplicating the row.

    The provenance sidecar (written by ingest_core.ingest_local_file) is the
    only source of truth here -- lineage is never reconstructed by guessing.
    """
    raw_path = Path(raw_file_path)
    sidecar_path = raw_path.with_name(raw_path.name + ".provenance.json")
    if not sidecar_path.exists():
        raise FileNotFoundError(
            f"No provenance sidecar for {raw_path}; every raw file must have one "
            "(written automatically by ingest_core.ingest_local_file)."
        )
    provenance = read_provenance_sidecar(sidecar_path)
    raw_source_file_id = provenance.sha256  # content-addressed: same bytes -> same lineage id

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute(
            """
            INSERT INTO raw_source_files (
                raw_source_file_id, source, source_url, league, dataset_type,
                file_path, retrieved_at, sha256, trust_status, license, registered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(raw_source_file_id) DO NOTHING
            """,
            (
                raw_source_file_id, provenance.source, provenance.source_url,
                provenance.league, provenance.dataset_type, str(raw_path),
                provenance.retrieved_at, provenance.sha256, provenance.trust_status,
                provenance.notes, _utc_now(),
            ),
        )
    return raw_source_file_id
