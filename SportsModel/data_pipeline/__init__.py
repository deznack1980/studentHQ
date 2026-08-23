"""NFL/NCAAF historical-data ingestion, provenance, and audit tooling.

This package is separate from the live odds-scanning pipeline (main.py,
odds_api.py, sportsmodel.prediction_ledger). It builds the immutable raw ->
normalized -> features data lake used to train independent football models.
Sportsbook odds are never a feature input here -- see training_manifest.py.
"""

from .cfbfastr_sources import iter_cfbfastr_sources, load_cfbfastr_sources
from .ingest_core import IngestTarget, SourceAdapter, ingest_local_file
from .nflverse_sources import iter_nflverse_sources, load_nflverse_sources
from .point_in_time import filter_visible_rows, is_visible_before_cutoff
from .provenance import Provenance, write_provenance_sidecar
from .sources import iter_configured_sources, load_sources

__all__ = [
    "IngestTarget",
    "SourceAdapter",
    "ingest_local_file",
    "Provenance",
    "write_provenance_sidecar",
    "iter_configured_sources",
    "load_sources",
    "iter_nflverse_sources",
    "load_nflverse_sources",
    "iter_cfbfastr_sources",
    "load_cfbfastr_sources",
    "is_visible_before_cutoff",
    "filter_visible_rows",
]
