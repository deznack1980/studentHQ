from __future__ import annotations

import sqlite3
from contextlib import closing

import pandas as pd

from .common import NormalizeSummary, new_id, utc_now
from .quarantine import QuarantinedRow, quarantine_rows_batch

"""Rankings normalization -- league-agnostic on purpose.

No real rankings raw file has been ingested for either league: NCAAF needs
the CollegeFootballData.com `/rankings` endpoint (CFBD_API_KEY not available
in this environment -- see data/sources_cfbfastr.yaml, `rankings: []`), and
NFL doesn't have a formal per-game poll input. This function exists so the
canonical `rankings` table and its point-in-time contract are implemented
and tested -- ready for whichever source eventually supplies real data --
without fabricating rows to make the entity list look complete.

Expects a pre-shaped DataFrame (league, poll_name, season, week, team_id,
rank, published_at) rather than parsing a specific vendor's raw layout,
since there is no real vendor file to parse yet.
"""

REQUIRED_COLUMNS = ("league", "poll_name", "season", "week", "team_id", "rank", "published_at")


def normalize_rankings(db_file: str, df: pd.DataFrame, *, raw_source_file_id: str) -> NormalizeSummary:
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_cols:
        raise ValueError(f"rankings dataframe missing required columns: {missing_cols}")

    rows_to_insert = []
    quarantined: list[QuarantinedRow] = []

    for idx, row in df.iterrows():
        if any(pd.isna(row.get(c)) for c in REQUIRED_COLUMNS):
            quarantined.append(QuarantinedRow("rankings", str(row.get("league")), "missing_required_field",
                                               raw_source_file_id, int(idx), row.to_dict()))
            continue
        rows_to_insert.append((
            new_id(), str(row["league"]), str(row["poll_name"]), int(row["season"]), int(row["week"]),
            str(row["team_id"]), int(row["rank"]), str(row["published_at"]),
            int(bool(row.get("known_at_is_approximated", False))),
            raw_source_file_id, utc_now(),
        ))

    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO rankings (
                ranking_id, league_id, poll_name, season, week, team_id, rank,
                published_at, known_at_is_approximated, raw_source_file_id, normalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(league_id, poll_name, season, week, team_id) DO NOTHING
            """,
            rows_to_insert,
        )
    quarantine_rows_batch(db_file, quarantined)
    return NormalizeSummary("rankings", len(df), len(rows_to_insert), len(quarantined))
