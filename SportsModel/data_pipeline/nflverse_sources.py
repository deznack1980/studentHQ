from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import yaml

DEFAULT_SOURCES_FILE = Path("data") / "sources_nflverse.yaml"
RELEASE_BASE_URL = "https://github.com/nflverse/nflverse-data/releases/download"

VALID_STATUSES = ("unverified", "trusted", "rejected")


@dataclass(frozen=True)
class NflverseSourceEntry:
    league: str
    dataset_type: str
    tag: str
    asset: str
    status: str
    license: str | None = None
    notes: str | None = None

    @property
    def source_url(self) -> str:
        return f"{RELEASE_BASE_URL}/{self.tag}/{self.asset}"


def load_nflverse_sources(sources_file: str | Path = DEFAULT_SOURCES_FILE) -> dict:
    path = Path(sources_file)
    if not path.exists():
        raise FileNotFoundError(f"Missing nflverse source registry: {path}")
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def iter_nflverse_sources(
    sources_file: str | Path = DEFAULT_SOURCES_FILE,
    *,
    dataset_type: str | None = None,
    status: str | None = None,
) -> Iterator[NflverseSourceEntry]:
    raw = load_nflverse_sources(sources_file)
    for league_code, dataset_types in raw.items():
        for type_code, entries in (dataset_types or {}).items():
            if dataset_type is not None and type_code.lower() != dataset_type.lower():
                continue
            for entry in entries or []:
                entry_status = str(entry.get("status", "unverified"))
                if entry_status not in VALID_STATUSES:
                    raise ValueError(
                        f"Invalid status {entry_status!r} for {league_code}/{type_code}/{entry.get('tag')}; "
                        f"must be one of {VALID_STATUSES}"
                    )
                if status is not None and entry_status != status:
                    continue
                yield NflverseSourceEntry(
                    league=league_code.upper(),
                    dataset_type=type_code,
                    tag=str(entry["tag"]),
                    asset=str(entry["asset"]),
                    status=entry_status,
                    license=entry.get("license"),
                    notes=entry.get("notes"),
                )
