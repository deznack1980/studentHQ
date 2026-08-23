"""NCAAF FBS-modeling-scope phase, Task 1: build a season-aware, auditable
team-division classification reference for NCAAF, sourced only from data
already ingested into this repo -- never inferred from team names, never
fabricated.

Source of truth: the raw cfbfastR schedule files already registered in
`raw_source_files` (the exact same files `normalize_games` used to build the
`games` table) carry `home_division`/`away_division` per game, per season --
"fbs", "fcs", "ii", "iii", or "NA". This is CFBD's own classification,
authoritative and already season-scoped (a team's division for season N
comes only from season N's own file, never from any other season), so using
it introduces no temporal leakage by construction.

This script is read-only against `data/normalized/football.db` (only reads
`raw_source_files` to discover which files are canonical) and against the
immutable raw CSVs -- it writes only a new, separate JSON artifact
(`data/manifests/ncaaf_team_division_by_season.json`). No canonical table,
schema, or manifest is touched or modified; no raw file is altered or
deleted.
"""
from __future__ import annotations

import csv
import json
import sqlite3
import subprocess
import uuid
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DB_FILE = "data/normalized/football.db"
OUT_PATH = Path("data") / "manifests" / "ncaaf_team_division_by_season.json"
LEAGUE = "NCAAF"


def _git_commit_sha() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _ncaaf_team_id(cfbd_team_id) -> str:
    """Mirrors SportsModel.data_pipeline.normalize.identity.ncaaf_team_id
    exactly (duplicated here, not imported, so this read-only audit script
    has zero import-time coupling to normalization internals) -- team_id
    must match `games.home_team_id`/`away_team_id` exactly for the
    classification to join correctly downstream."""
    return f"NCAAF-{int(float(cfbd_team_id))}"


def registered_schedule_files(db_file: str = DB_FILE) -> list[dict]:
    """The canonical list of raw schedule files this repo actually
    normalized into `games` -- the single source of truth for which raw
    file is authoritative per season (some seasons have a second,
    unregistered duplicate raw file on disk from a re-fetch; those are
    deliberately excluded here to guarantee this classification aligns
    exactly with what's in `games`)."""
    with closing(sqlite3.connect(db_file)) as conn:
        rows = conn.execute(
            "SELECT raw_source_file_id, file_path, sha256 FROM raw_source_files "
            "WHERE league = ? AND dataset_type = 'schedules_results' ORDER BY file_path",
            (LEAGUE,),
        ).fetchall()
    return [{"raw_source_file_id": r[0], "file_path": r[1], "sha256": r[2]} for r in rows]


def build_classification(db_file: str = DB_FILE) -> dict:
    files = registered_schedule_files(db_file)
    if not files:
        raise RuntimeError(f"No registered {LEAGUE} schedules_results raw files found in {db_file}.")

    by_season_team: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    team_names: dict[str, str] = {}
    source_files_used: list[dict] = []

    for f in files:
        path = Path(f["file_path"])
        if not path.exists():
            raise FileNotFoundError(f"Registered raw file missing from disk: {path}")
        seasons_seen_in_file: set[int] = set()
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                season = int(row["season"])
                seasons_seen_in_file.add(season)
                for id_col, name_col, div_col in (("home_id", "home_team", "home_division"), ("away_id", "away_team", "away_division")):
                    raw_id = row.get(id_col)
                    if raw_id in (None, "", "NA"):
                        continue
                    team_id = _ncaaf_team_id(raw_id)
                    division = row.get(div_col) or "NA"
                    division = "unknown" if division == "NA" else division
                    by_season_team[season][team_id].add(division)
                    team_names.setdefault(team_id, row.get(name_col, ""))
        source_files_used.append({**f, "seasons_covered": sorted(seasons_seen_in_file)})

    classification: dict[str, dict[str, str]] = {}
    conflicts: list[dict] = []
    division_counts_by_season: dict[str, dict[str, int]] = {}

    for season, team_divs in by_season_team.items():
        season_key = str(season)
        classification[season_key] = {}
        counts: Counter = Counter()
        for team_id, divisions in team_divs.items():
            non_unknown = divisions - {"unknown"}
            if len(non_unknown) > 1:
                conflicts.append({"season": season, "team_id": team_id, "divisions_seen": sorted(divisions)})
                verdict = "conflict"
            elif len(non_unknown) == 1:
                verdict = next(iter(non_unknown))
            else:
                verdict = "unknown"
            classification[season_key][team_id] = verdict
            counts[verdict] += 1
        division_counts_by_season[season_key] = dict(counts)

    return {
        "manifest_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "league": LEAGUE,
        "source_description": (
            "CFBD/cfbfastR-data schedules_results home_division/away_division fields, per game, "
            "per season -- season-scoped by construction (each season's classification comes only "
            "from that season's own raw file, never from any other season)."
        ),
        "code_git_commit_sha": _git_commit_sha(),
        "source_files": source_files_used,
        "seasons": sorted(int(s) for s in classification),
        "division_values": ["fbs", "fcs", "ii", "iii", "unknown", "conflict"],
        "division_counts_by_season": division_counts_by_season,
        "conflicts": conflicts,
        "team_names": team_names,
        "classification_by_season": classification,
    }


def main() -> None:
    result = build_classification()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, sort_keys=True)
    print(f"Wrote {OUT_PATH}")
    print(f"Seasons: {result['seasons']}")
    print(f"Conflicts found: {len(result['conflicts'])}")
    for season in result["seasons"]:
        print(season, result["division_counts_by_season"][str(season)])


if __name__ == "__main__":
    main()
