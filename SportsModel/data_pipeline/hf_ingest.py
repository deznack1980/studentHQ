from __future__ import annotations

from pathlib import Path
from typing import Callable

from .audit import DatasetAuditReport
from .ingest_core import (
    DEFAULT_DATA_ROOT,
    IngestTarget,
    Provenance,
    ingest_local_file,
    log_ingestion_failure,
)
from .ingest_core import _utc_now  # noqa: F401 -- re-exported for test patching compatibility
from .sources import SourceEntry

# Injected so tests never hit the network: default downloader wraps huggingface_hub.
DownloaderFn = Callable[..., str]


def _default_downloader(*, repo_id: str, filename: str, repo_type: str, revision: str | None) -> str:
    from huggingface_hub import hf_hub_download

    return hf_hub_download(repo_id=repo_id, filename=filename, repo_type=repo_type, revision=revision)


def ingest_hf_file(
    entry: SourceEntry,
    *,
    data_root: str | Path = DEFAULT_DATA_ROOT,
    db_file: str | None = None,
    downloader: DownloaderFn = _default_downloader,
    run_audit: bool = True,
) -> tuple[Provenance, DatasetAuditReport | None]:
    """Hugging Face adapter: resolve one configured HF dataset file to a local
    path, then hand off to the source-agnostic `ingest_local_file` core.

    This is intentionally a thin wrapper -- Hugging Face is one ingestion
    adapter among several, not the data layer itself. Every other adapter
    (a plain HTTP/GitHub-release download, a vendor API client, ...) fetches
    its own local copy and calls `ingest_core.ingest_local_file` the same way.

    `downloader` is injectable so tests can run without network access.
    """
    started_at = _utc_now()
    provider = f"huggingface:{entry.repo_id}"

    try:
        downloaded_path = Path(
            downloader(
                repo_id=entry.repo_id,
                filename=entry.filename,
                repo_type=entry.repo_type,
                revision=entry.revision,
            )
        )
    except Exception as exc:
        if db_file:
            log_ingestion_failure(
                db_file, provider=provider, league_id=entry.league,
                dataset=entry.dataset_type, started_at=started_at, error=exc,
            )
        raise

    target = IngestTarget(
        source=provider,
        source_url=entry.source_url,
        dataset_id=entry.repo_id,
        league=entry.league,
        dataset_type=entry.dataset_type,
        filename=entry.filename,
        status=entry.status,
        notes=entry.notes,
        revision=entry.revision,
    )
    return ingest_local_file(downloaded_path, target, data_root=data_root, db_file=db_file, run_audit=run_audit)
