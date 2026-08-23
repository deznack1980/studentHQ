from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Provenance:
    """Provenance metadata that must travel with every ingested dataset file.

    Required by the data-architecture spec: source, source URL/dataset identifier,
    retrieved_at, observed_at, source_published_at, season, league.
    """

    source: str
    source_url: str
    dataset_id: str | None
    league: str
    dataset_type: str
    file_name: str
    retrieved_at: str
    observed_at: str | None
    source_published_at: str | None
    season: str | None
    row_count: int | None = None
    sha256: str | None = None
    revision: str | None = None
    trust_status: str = "unverified"
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)


def write_provenance_sidecar(data_file: Path, provenance: Provenance) -> Path:
    """Write a `<file>.provenance.json` sidecar next to an immutable raw file."""
    sidecar_path = data_file.with_name(data_file.name + ".provenance.json")
    sidecar_path.write_text(provenance.to_json(), encoding="utf-8")
    return sidecar_path


def read_provenance_sidecar(sidecar_path: Path) -> Provenance:
    payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
    return Provenance(**payload)
