from __future__ import annotations

from datetime import datetime
from typing import Iterable, Mapping, TypeVar

T = TypeVar("T", bound=Mapping[str, object])

"""Point-in-time enforcement primitive.

The one rule from docs/canonical_football_schema.md: a fact may be used for
a training row about game G (kickoff `data_cutoff_at`) only if the fact's own
knowability timestamp (`known_at`) is at or before that cutoff. This module
is the single, tested place that rule is implemented so the eventual
normalization/feature-engineering code depends on one reviewed function
instead of every call site re-deriving the comparison (and risking getting
the boundary or timezone handling wrong).

No feature engineering lives here -- this is a guard rail, not a feature.
"""


def _parse(ts: str) -> datetime:
    # datetime.fromisoformat handles "...+00:00"; normalize a trailing "Z" first.
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def is_visible_before_cutoff(known_at: str, data_cutoff_at: str) -> bool:
    """True if a fact known at `known_at` was actually available by `data_cutoff_at`.

    Inclusive: a fact known exactly at the cutoff counts as available (e.g. an
    injury report published the same instant as kickoff is, in practice, the
    report used to set the game's pregame lines -- excluding it would be
    needlessly conservative in a way the data can't actually distinguish).
    Both timestamps must be ISO 8601; naive and aware datetimes must not be
    mixed, since that's exactly the kind of silent bug that causes leakage.
    """
    known = _parse(known_at)
    cutoff = _parse(data_cutoff_at)
    if (known.tzinfo is None) != (cutoff.tzinfo is None):
        raise ValueError(
            f"Cannot compare naive and timezone-aware timestamps: known_at={known_at!r}, "
            f"data_cutoff_at={data_cutoff_at!r}. Leakage-safety requires unambiguous timestamps."
        )
    return known <= cutoff


def is_strictly_before_cutoff(source_time: str, data_cutoff_at: str) -> bool:
    """True if `source_time` is strictly earlier than `data_cutoff_at`.

    Used for postgame/historical facts (final scores, plays, team/player
    game stats, snap counts): these are eligible only when their SOURCE
    game's own commence_time is strictly earlier than the target game's
    cutoff -- same-game and future-game records are always forbidden,
    exactly at the boundary included. This is deliberately a separate,
    stricter function from `is_visible_before_cutoff` (which is inclusive)
    rather than a caller-supplied flag, so the strict/inclusive choice can
    never be accidentally flipped at a call site.
    """
    source = _parse(source_time)
    cutoff = _parse(data_cutoff_at)
    if (source.tzinfo is None) != (cutoff.tzinfo is None):
        raise ValueError(
            f"Cannot compare naive and timezone-aware timestamps: source_time={source_time!r}, "
            f"data_cutoff_at={data_cutoff_at!r}. Leakage-safety requires unambiguous timestamps."
        )
    return source < cutoff


def filter_visible_rows(
    rows: Iterable[T], *, known_at_field: str, data_cutoff_at: str
) -> list[T]:
    """Keep only rows whose `known_at_field` timestamp is visible by the cutoff.

    A row missing the known_at_field, or with an unparseable timestamp, is
    dropped rather than assumed safe -- point-in-time correctness fails
    closed, not open.
    """
    visible: list[T] = []
    for row in rows:
        value = row.get(known_at_field)
        if not value:
            continue
        try:
            if is_visible_before_cutoff(str(value), data_cutoff_at):
                visible.append(row)
        except (ValueError, TypeError):
            continue
    return visible
