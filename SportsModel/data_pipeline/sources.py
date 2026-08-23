from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import yaml

DEFAULT_SOURCES_FILE = Path("data") / "sources.yaml"

VALID_STATUSES = ("unverified", "trusted", "rejected")


@dataclass(frozen=True)
class SourceEntry:
    league: str
    dataset_type: str
    repo_id: str
    filename: str
    source_url: str
    status: str
    repo_type: str = "dataset"
    notes: str | None = None
    revision: str | None = None


def load_sources(sources_file: str | Path = DEFAULT_SOURCES_FILE) -> dict[str, Any]:
    path = Path(sources_file)
    if not path.exists():
        raise FileNotFoundError(f"Missing dataset source registry: {path}")
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    return raw


def iter_configured_sources(
    sources_file: str | Path = DEFAULT_SOURCES_FILE,
    *,
    league: str | None = None,
    dataset_type: str | None = None,
    status: str | None = None,
) -> Iterator[SourceEntry]:
    """Yield configured HF dataset entries, optionally filtered.

    The registry is a plain YAML file (data/sources.yaml) so dataset IDs are
    never hard-coded into the ingestion code -- new leagues/dataset types/
    datasets are added by editing that file.
    """
    raw = load_sources(sources_file)
    for league_code, dataset_types in raw.items():
        if league is not None and league_code.lower() != league.lower():
            continue
        for type_code, entries in (dataset_types or {}).items():
            if dataset_type is not None and type_code.lower() != dataset_type.lower():
                continue
            for entry in entries or []:
                entry_status = str(entry.get("status", "unverified"))
                if entry_status not in VALID_STATUSES:
                    raise ValueError(
                        f"Invalid status {entry_status!r} for {league_code}/{type_code}/{entry.get('repo_id')}; "
                        f"must be one of {VALID_STATUSES}"
                    )
                if status is not None and entry_status != status:
                    continue
                yield SourceEntry(
                    league=league_code.upper(),
                    dataset_type=type_code,
                    repo_id=str(entry["repo_id"]),
                    filename=str(entry["filename"]),
                    source_url=str(entry["source_url"]),
                    status=entry_status,
                    repo_type=str(entry.get("repo_type", "dataset")),
                    notes=entry.get("notes"),
                    revision=entry.get("revision"),
                )
