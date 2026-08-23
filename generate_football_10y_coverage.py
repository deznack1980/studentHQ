"""Priority 2 (docs/TRAINING_READINESS_10Y.md): regenerate the 2016-2025
NFL/NCAAF dataset coverage matrix at docs/football_10y_coverage.md against
the widened raw + normalized store. Read-only -- numbers are queried
directly, never estimated. Run after ingest + normalize for both leagues.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

DB = "data/normalized/football.db"
OUT_MD = Path("docs") / "football_10y_coverage.md"
SEASONS = list(range(2016, 2026))

# (label, kind) where kind selects how season is resolved for that table.
#   "direct"   -> table has its own `season` column
#   "via_game" -> join games on game_id for season
#   "via_file" -> derive season from the raw_source_files.file_path filename
#                 (one file per season, season is the last _YYYY before .csv/.parquet)
DATASET_CLASSES: dict[str, tuple[str, str]] = {
    "games/results": ("games", "self"),
    "play-by-play": ("plays", "via_game"),
    "team game stats": ("team_game_stats", "via_game"),
    "player game stats": ("player_game_stats", "via_game"),
    "rosters": ("rosters", "direct"),
    "snap counts": ("snap_counts", "via_game"),
    "injuries": ("injuries", "direct"),
    "depth charts": ("depth_charts", "via_file"),
    "participation": (None, "not_normalized"),
    "rankings": ("rankings", "direct"),
}


def _counts_direct(conn, table, league) -> dict[int, int]:
    return {
        r[0]: r[1] for r in conn.execute(
            f"SELECT season, COUNT(*) FROM {table} WHERE league_id = ? AND season BETWEEN ? AND ? GROUP BY season",
            (league, SEASONS[0], SEASONS[-1]),
        )
    }


def _counts_self(conn, league) -> dict[int, int]:
    return _counts_direct(conn, "games", league)


def _counts_via_game(conn, table, league) -> dict[int, int]:
    return {
        r[0]: r[1] for r in conn.execute(
            f"""
            SELECT g.season, COUNT(*) FROM {table} t
            JOIN games g ON g.game_id = t.game_id
            WHERE g.league_id = ? AND g.season BETWEEN ? AND ?
            GROUP BY g.season
            """,
            (league, SEASONS[0], SEASONS[-1]),
        )
    }


def _counts_via_file(conn, table, league) -> dict[int, int]:
    counts: dict[int, int] = {}
    for season in SEASONS:
        row = conn.execute(
            f"""
            SELECT COUNT(*) FROM {table} t
            JOIN raw_source_files rsf ON rsf.raw_source_file_id = t.raw_source_file_id
            WHERE rsf.league = ? AND rsf.file_path LIKE ?
            """,
            (league, f"%_{season}.%"),
        ).fetchone()
        if row[0]:
            counts[season] = row[0]
    return counts


def _raw_season_coverage(conn, league, dataset_type) -> dict[int, bool]:
    """Per season, whether a raw source plausibly covers it, distinguishing
    two real source shapes:
      - per-season files (e.g. play_by_play_{season}.csv/parquet): a season
        with no matching filename genuinely has no source (e.g. NCAAF PBP
        2022-2025, which cfbfastR-data simply never published) -> False.
      - one combined full-history file (e.g. NFL's player_stats.csv,
        games.csv): filenames carry no season, so every season is *possibly*
        covered -- whether it actually is gets resolved by the normalized
        row count (0 rows there is a real, reportable PARTIAL, not proof of
        "no source", since e.g. player_stats.csv genuinely has no 2025 rows
        yet even though the file itself is real and ingested)."""
    paths = [
        row[0] for row in conn.execute(
            "SELECT file_path FROM raw_source_files WHERE league = ? AND dataset_type = ?",
            (league, dataset_type),
        )
    ]
    if not paths:
        return {season: False for season in SEASONS}
    per_season_matches = {season: any(f"_{season}." in p for p in paths) for season in SEASONS}
    if any(per_season_matches.values()):
        return per_season_matches  # confirmed per-season file naming -- trust it
    return {season: True for season in SEASONS}  # combined single file -- can't rule out by name


RAW_DATASET_TYPE = {
    "games/results": "schedules_results",
    "play-by-play": "play_by_play",
    "player game stats": "player_stats",
    "rosters": "rosters",
    "snap counts": "snap_counts",
    "injuries": "injuries",
    "depth charts": "depth_charts",
    "participation": "participation",
}


def build_league_section(conn, league: str) -> str:
    lines = [f"## {league}", "", "| Dataset | " + " | ".join(str(s) for s in SEASONS) + " |",
             "|---|" + "---|" * len(SEASONS)]

    counts_by_class: dict[str, dict[int, int]] = {}
    for label, (table, kind) in DATASET_CLASSES.items():
        if kind == "self":
            counts_by_class[label] = _counts_self(conn, league)
        elif kind == "direct":
            counts_by_class[label] = _counts_direct(conn, table, league)
        elif kind == "via_game":
            counts_by_class[label] = _counts_via_game(conn, table, league)
        elif kind == "via_file":
            counts_by_class[label] = _counts_via_file(conn, table, league)
        else:
            counts_by_class[label] = {}

    for label in DATASET_CLASSES:
        counts = counts_by_class[label]
        raw_dataset_type = RAW_DATASET_TYPE.get(label)
        raw_coverage = _raw_season_coverage(conn, league, raw_dataset_type) if raw_dataset_type else {}
        cells = []
        for season in SEASONS:
            n = counts.get(season, 0)
            season_has_raw = raw_coverage.get(season, False)
            if label == "participation":
                status = "NOT INGESTED (raw ingested, no normalization path)" if season_has_raw else "UNAVAILABLE"
            elif n > 0:
                status = f"COMPLETE ({n})"
            elif season_has_raw:
                status = "PARTIAL (0 normalized -- source ingested but does not cover this season)"
            else:
                status = "UNAVAILABLE"
            cells.append(status)
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    with closing(sqlite3.connect(DB)) as conn:
        header = (
            "# 2016-2025 football dataset coverage matrix (NFL / NCAAF)\n\n"
            "Priority 2 deliverable (`docs/TRAINING_READINESS_10Y.md`). "
            "Generated against `data/normalized/football.db` after the "
            "2016-2025 ingest + normalize backfill. Every number is queried "
            "directly (games/results self-counted; play-by-play, team/player "
            "game stats, snap counts joined through `games` by season; "
            "rosters/injuries/rankings use their own `season` column; depth "
            "charts derives season from its raw source filename, one file "
            "per season). `COMPLETE (n)` means n normalized rows exist for "
            "that league/season/dataset. `PARTIAL` means the raw file was "
            "ingested but zero rows normalized (e.g. a schema/coverage "
            "mismatch). `NOT INGESTED` means a raw file was pulled but no "
            "normalization path exists for that entity yet (participation: "
            "same finding as the prior single-season phase -- the canonical "
            "schema has no `participation` table). `UNAVAILABLE` means no "
            "source was found at all -- nothing is fabricated to fill a gap.\n\n"
            "See `docs/football_training_eligibility_matrix.md` for how "
            "this coverage translates into training eligibility, and "
            "`data/sources_nflverse.yaml` / `data/sources_cfbfastr.yaml` for "
            "exact per-season source URLs and licensing.\n\n"
        )
        nfl_section = build_league_section(conn, "NFL")
        ncaaf_section = build_league_section(conn, "NCAAF")

        gap_notes = (
            "## Known, documented gaps (not fabricated, not worked around)\n\n"
            "- **NCAAF play-by-play stops at 2021.** cfbfastR-data has no "
            "2022-2025 PBP files upstream (confirmed by directly listing the "
            "repo) -- 2022-2025 NCAAF play-by-play, team_game_stats (derived "
            "from plays), and any efficiency feature relying on them are "
            "UNAVAILABLE for those seasons, not partially estimated.\n"
            "- **NCAAF has no injuries, snap counts, depth charts, "
            "participation, or rankings source at all** in this environment "
            "(no `CFBD_API_KEY`) -- UNAVAILABLE for every season.\n"
            "- **NFL has no rankings source** -- there is no formal weekly "
            "poll analogous to AP/Coaches for the NFL. UNAVAILABLE by "
            "construction, not a missing ingestion.\n"
            "- **Participation (NFL) is raw-ingested for 2016-2025 but not "
            "normalized** -- the canonical schema has no `participation` "
            "table yet (same finding as the prior single-season phase, "
            "still true). Raw files with full provenance exist at "
            "`data/raw/nfl/participation/`, ready for a future normalization "
            "pass.\n"
        )

        OUT_MD.write_text(header + nfl_section + "\n" + ncaaf_section + "\n" + gap_notes, encoding="utf-8")
        print(f"Wrote {OUT_MD}")


if __name__ == "__main__":
    main()
