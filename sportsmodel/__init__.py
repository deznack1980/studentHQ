"""Shared SportsModel platform primitives."""

from .leagues import LeagueDefinition, get_league, list_leagues
from .migrations import apply_migrations, current_schema_version

__all__ = [
    "LeagueDefinition",
    "apply_migrations",
    "current_schema_version",
    "get_league",
    "list_leagues",
]
