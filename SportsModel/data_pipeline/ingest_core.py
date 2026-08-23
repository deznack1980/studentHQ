from __future__ import annotations

import hashlib
import shutil
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import pandas as pd

from .audit import DatasetAuditReport, audit_dataframe, write_audit_report
from .provenance import Provenance, write_provenance_sidecar

DEFAULT_DATA_ROOT = Path("data")


@dataclass(frozen=True)
class IngestTarget:
    """Source-agnostic description of one file to pull into the raw data lake.

    Every adapter (Hugging Face, a plain HTTP/GitHub-release URL, a vendor API
    client, ...) resolves its own config into one of these and hands it to
    `ingest_local_file` along with the local path it already downloaded to.
    Nothing past this point knows or cares which adapter produced the file --
    this is the single choke point every source funnels through on the way
    to raw storage / provenance / audit, per the source -> raw -> provenance ->
    audit -> normalization -> features -> training pipeline.
    """

    source: str  # e.g. "huggingface:acme/nfl", "http:collegefootballdata.com"
    source_url: str
    dataset_id: str | None
    league: str
    dataset_type: str
    filename: str
    status: str = "unverified"
    notes: str | None = None
    revision: str | None = None


class SourceAdapter(Protocol):
    """What a new ingestion adapter must implement.

    `fetch` downloads/exports whatever the source needs to a local file and
    returns that path; `ingest_local_file` takes it from there. Adapters must
    never write directly into data/raw -- only ingest_local_file does, so the
    immutability/provenance/audit guarantees are enforced in exactly one place
    regardless of how many sources exist.
    """

    def fetch(self, target: IngestTarget) -> Path: ...


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_tabular(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path, low_memory=False)
    if suffix in (".parquet", ".pq"):
        return pd.read_parquet(path)
    if suffix in (".json", ".jsonl"):
        return pd.read_json(path, lines=suffix == ".jsonl")
    raise ValueError(f"Unsupported tabular file extension for audit: {suffix}")


def _log_ingestion_run(
    db_file: str,
    *,
    provider: str,
    league_id: str,
    dataset: str,
    status: str,
    rows_received: int,
    started_at: str,
    error_message: str | None = None,
) -> None:
    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute(
            """
            INSERT INTO data_ingestion_runs (
                ingestion_run_id, provider, league_id, dataset, started_at,
                completed_at, status, rows_received, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()), provider, league_id, dataset, started_at,
                _utc_now(), status, rows_received, error_message,
            ),
        )


def ingest_local_file(
    local_path: Path,
    target: IngestTarget,
    *,
    data_root: str | Path = DEFAULT_DATA_ROOT,
    db_file: str | None = None,
    run_audit: bool = True,
) -> tuple[Provenance, DatasetAuditReport | None]:
    """Move an already-downloaded file into the immutable raw store and audit it.

    Source-agnostic: any adapter that has already fetched `local_path` calls
    this. Writes:
      data/raw/<league>/<dataset_type>/<retrieved_at-stamp>__<filename>   (never overwritten)
      data/raw/.../<...>.provenance.json                                 (sidecar, sibling)
      data/audit/<league>/<dataset_type>__<stamp>.{json,md}              (if run_audit)
    """
    dataset_dir = Path(data_root) / "raw" / target.league.lower() / target.dataset_type
    dataset_dir.mkdir(parents=True, exist_ok=True)

    retrieved_at = _utc_now()
    stamp = retrieved_at.replace(":", "").replace("-", "").split(".")[0]
    safe_filename = target.filename.replace("/", "__")
    dest_path = dataset_dir / f"{stamp}__{safe_filename}"
    if dest_path.exists():
        raise FileExistsError(f"Immutable raw file already exists, refusing to overwrite: {dest_path}")
    shutil.copy2(local_path, dest_path)

    row_count: int | None = None
    audit_report: DatasetAuditReport | None = None
    audit_error: str | None = None
    try:
        df = _read_tabular(dest_path)
        row_count = len(df)
        if run_audit:
            audit_report = audit_dataframe(
                df,
                dataset_source=target.source,
                source_url=target.source_url,
                league=target.league,
                dataset_type=target.dataset_type,
                trust_status=target.status,
                trust_notes=target.notes,
            )
            write_audit_report(audit_report, data_root=data_root)
    except ValueError:
        pass  # not a tabular file (e.g. an image archive); provenance still recorded
    except Exception as exc:
        # The raw file is downloaded and must keep its provenance sidecar regardless of
        # whether this environment can audit it (e.g. a parquet engine blocked by local
        # OS policy, or a malformed file from an untrusted source). Ingestion pipelines
        # must fail gracefully when an optional format engine is unavailable.
        audit_error = f"{exc.__class__.__name__}: {exc}"

    provenance = Provenance(
        source=target.source,
        source_url=target.source_url,
        dataset_id=target.dataset_id,
        league=target.league,
        dataset_type=target.dataset_type,
        file_name=dest_path.name,
        retrieved_at=retrieved_at,
        observed_at=retrieved_at,
        source_published_at=None,
        season=None,
        row_count=row_count,
        sha256=_sha256_file(dest_path),
        revision=target.revision,
        trust_status=target.status,
        notes=(f"{target.notes or ''}\nAUDIT FAILED: {audit_error}".strip() if audit_error else target.notes),
    )
    write_provenance_sidecar(dest_path, provenance)

    if db_file:
        _log_ingestion_run(
            db_file, provider=target.source, league_id=target.league,
            dataset=target.dataset_type, status="succeeded",
            rows_received=row_count or 0, started_at=retrieved_at,
        )

    return provenance, audit_report


def log_ingestion_failure(
    db_file: str, *, provider: str, league_id: str, dataset: str, started_at: str, error: Exception,
) -> None:
    _log_ingestion_run(
        db_file, provider=provider, league_id=league_id, dataset=dataset,
        status="failed", rows_received=0, started_at=started_at, error_message=str(error),
    )
