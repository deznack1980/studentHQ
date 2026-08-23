"""Canonical football normalization layer.

raw (immutable) -> normalized (this package, data/normalized/football.db,
gitignored/regenerable) -> [future] point-in-time features -> [future] training.

Governing invariant: a fact may influence a pregame row for game G only if
it was actually knowable at or before G's cutoff. See
docs/canonical_football_schema.md and point_in_time.py.
"""

from .identity import build_canonical_game_id, ncaaf_team_id, nfl_team_id
from .quarantine import quarantine_counts
from .schema import apply_normalization_schema

__all__ = [
    "apply_normalization_schema",
    "build_canonical_game_id",
    "nfl_team_id",
    "ncaaf_team_id",
    "quarantine_counts",
]
