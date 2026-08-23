from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable

from .audit import DatasetAuditReport
from .cfbfastr_sources import CfbfastrSourceEntry
from .ingest_core import (
    DEFAULT_DATA_ROOT,
    IngestTarget,
    Provenance,
    ingest_local_file,
    log_ingestion_failure,
)
from .ingest_core import _utc_now

# Injected so tests never hit the network.
DownloaderFn = Callable[[str], str]


def _default_downloader(url: str) -> str:
    """Stream a raw.githubusercontent.com file to a local temp file, return its path."""
    import requests

    with requests.get(url, stream=True, timeout=120) as response:
        response.raise_for_status()
        suffix = Path(url).suffix or ".bin"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fh:
            for chunk in response.iter_content(chunk_size=1 << 20):
                fh.write(chunk)
            return fh.name


def ingest_cfbfastr_file(
    entry: CfbfastrSourceEntry,
    *,
    data_root: str | Path = DEFAULT_DATA_ROOT,
    db_file: str | None = None,
    downloader: DownloaderFn = _default_downloader,
    run_audit: bool = True,
) -> tuple[Provenance, DatasetAuditReport | None]:
    """cfbfastR-data adapter: download one file committed to the
    sportsdataverse/cfbfastR-data GitHub repo, then hand off to the
    source-agnostic `ingest_local_file` core -- same shape as the Hugging
    Face and nflverse adapters, different fetch mechanism only.
    """
    started_at = _utc_now()
    provider = f"cfbfastr:{entry.repo}/{entry.path}"

    try:
        downloaded_path = Path(downloader(entry.source_url))
    except Exception as exc:
        if db_file:
            log_ingestion_failure(
                db_file, provider=provider, league_id=entry.league,
                dataset=entry.dataset_type, started_at=started_at, error=exc,
            )
        raise

    license_note = f"License: {entry.license}. " if entry.license else ""
    target = IngestTarget(
        source=provider,
        source_url=entry.source_url,
        dataset_id=f"cfbfastr-data:{entry.path}",
        league=entry.league,
        dataset_type=entry.dataset_type,
        filename=entry.filename,
        status=entry.status,
        notes=f"{license_note}{entry.notes or ''}".strip() or None,
        revision=entry.branch,
    )
    return ingest_local_file(downloaded_path, target, data_root=data_root, db_file=db_file, run_audit=run_audit)
