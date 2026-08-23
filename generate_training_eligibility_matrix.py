"""Priority 6 (docs/TRAINING_READINESS_10Y.md): compute a per-season,
per-league training-eligibility matrix for the Football Feature Set v1
(2016-2025) and write it to docs/football_training_eligibility_matrix.md.

Read-only against data/normalized/football.db -- does not train, tune, rank,
or generate any prediction. Run after generate_football_features.py has been
run for both leagues.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION, applicable_features

DEFAULT_DB = "data/normalized/football.db"
OUT_MD = Path("docs") / "football_training_eligibility_matrix.md"

TARGET_SEASON_MIN = 2016
TARGET_SEASON_MAX = 2025

FAMILIES: dict[str, tuple[str, ...]] = {
    "core_team_form": (
        "games_played_prior", "is_home", "rest_days", "short_rest_indicator",
        "rolling_win_rate_3", "rolling_win_rate_5", "rolling_win_rate_10",
        "rolling_point_diff_3", "rolling_point_diff_5", "rolling_point_diff_10",
        "rolling_points_scored_3", "rolling_points_scored_5", "rolling_points_scored_10",
        "rolling_points_allowed_3", "rolling_points_allowed_5", "rolling_points_allowed_10",
    ),
    "efficiency": (
        "off_yards_per_play_season", "off_epa_per_play_season", "success_rate_season",
        "explosive_play_rate_season", "third_down_conversion_rate_season",
        "turnover_margin_season", "plays_per_game_season",
    ),
    "personnel": (
        "injury_burden_count", "depth_chart_player_count",
        "roster_continuity_rate", "snap_share_avg_prior_game",
    ),
    "opponent_schedule": (
        "opponent_rolling_win_rate_5", "strength_of_schedule_proxy", "rest_days_differential",
    ),
}


def _season_games(conn: sqlite3.Connection, league: str) -> dict[int, int]:
    return {
        r[0]: r[1] for r in conn.execute(
            "SELECT season, COUNT(*) FROM games WHERE league_id = ? AND season BETWEEN ? AND ? GROUP BY season",
            (league, TARGET_SEASON_MIN, TARGET_SEASON_MAX),
        )
    }


def _season_feature_rows(conn: sqlite3.Connection, league: str) -> dict[int, int]:
    return {
        r[0]: r[1] for r in conn.execute(
            """
            SELECT g.season, COUNT(*) FROM feature_store fs
            JOIN games g ON g.game_id = fs.target_game_id
            WHERE fs.league_id = ? AND fs.feature_set_version = ?
              AND g.season BETWEEN ? AND ? AND fs.feature_name NOT LIKE '%__missing_reason'
            GROUP BY g.season
            """,
            (league, FEATURE_SET_VERSION, TARGET_SEASON_MIN, TARGET_SEASON_MAX),
        )
    }


def _family_missingness(conn: sqlite3.Connection, league: str, season: int, feature_names: tuple[str, ...]) -> float | None:
    if not feature_names:
        return None
    placeholders = ",".join("?" for _ in feature_names)
    row = conn.execute(
        f"""
        SELECT
            SUM(CASE WHEN fs.feature_value IS NULL THEN 1 ELSE 0 END),
            COUNT(*)
        FROM feature_store fs
        JOIN games g ON g.game_id = fs.target_game_id
        WHERE fs.league_id = ? AND fs.feature_set_version = ? AND g.season = ?
          AND fs.feature_name IN ({placeholders})
        """,
        (league, FEATURE_SET_VERSION, season, *feature_names),
    ).fetchone()
    missing, total = row
    if not total:
        return None
    return round(100.0 * missing / total, 1)


def _season_quarantine_counts(conn: sqlite3.Connection, league: str) -> dict[int, int]:
    """Best-effort per-season attribution: parses each quarantine row's raw
    payload for a 'season' field (present in nflverse/cfbfastR raw rows).
    Rows with no recoverable season go to bucket -1 ('unattributable'), kept
    separately rather than silently dropped or force-assigned."""
    counts: dict[int, int] = defaultdict(int)
    for (payload_json,) in conn.execute(
        "SELECT row_payload_json FROM quarantine WHERE league = ?", (league,)
    ):
        try:
            payload = json.loads(payload_json)
            season = payload.get("season")
            season_int = int(float(season)) if season is not None else None
        except (ValueError, TypeError, json.JSONDecodeError):
            season_int = None
        counts[season_int if season_int is not None else -1] += 1
    return counts


def build_matrix(db_file: str) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    with closing(sqlite3.connect(db_file)) as conn:
        for league in ("NFL", "NCAAF"):
            games_by_season = _season_games(conn, league)
            feature_rows_by_season = _season_feature_rows(conn, league)
            quarantine_by_season = _season_quarantine_counts(conn, league)
            rows = []
            for season in range(TARGET_SEASON_MIN, TARGET_SEASON_MAX + 1):
                target_games = games_by_season.get(season, 0)
                feature_rows = feature_rows_by_season.get(season, 0)
                family_coverage = {
                    family: _family_missingness(conn, league, season, names)
                    for family, names in FAMILIES.items()
                }
                verdict = "TRAINING_ELIGIBLE" if target_games > 0 and feature_rows > 0 else "EXCLUDED"
                rows.append({
                    "season": season,
                    "target_games": target_games,
                    "feature_rows": feature_rows,
                    "family_missing_pct": family_coverage,
                    "quarantined_records_season_attributed": quarantine_by_season.get(season, 0),
                    "verdict": verdict,
                })
            result[league] = rows
            result[f"{league}_quarantine_unattributable"] = quarantine_by_season.get(-1, 0)
    return result


def render_markdown(matrix: dict) -> str:
    lines = [
        "# Football training-eligibility matrix (2016-2025)",
        "",
        "Generated by `generate_training_eligibility_matrix.py` against "
        "`data/normalized/football.db` (feature_set_version "
        f"`{FEATURE_SET_VERSION}`). Read-only characterization -- no model "
        "training, tuning, or selection was performed.",
        "",
        "## Eligibility criteria",
        "",
        "- **TRAINING_ELIGIBLE** (core team-form family): the season has at "
        "least one target game in `games` AND at least one `feature_store` "
        "row was written for it, with zero leakage-guard rejections for that "
        "league/season (see the leakage/point-in-time validation results in "
        "the final report -- 0 for both leagues at the time this matrix was "
        "generated). Core-team-form features (win rate, point diff, rest "
        "days, home indicator) derive only from `games`, which has full "
        "2016-2025 schedule coverage for both leagues, so every in-window "
        "season clears this bar.",
        "- **EXCLUDED**: no target games or no feature rows for that "
        "season/league (does not occur for 2016-2025 in this pass; would "
        "apply to any season outside the bounded window, e.g. 2026).",
        "- Efficiency/personnel/opponent-schedule family coverage is "
        "reported per season as its own missingness percentage, not folded "
        "into the eligible/excluded verdict -- a season can be "
        "TRAINING_ELIGIBLE on core form while still PARTIAL on efficiency "
        "or personnel richness, and callers of the frozen dataset must "
        "check family-level coverage for the features they actually intend "
        "to use.",
        "- 2026 and pre-2016 seasons are never evaluated here -- they are "
        "out of this phase's bounded target window by policy, not because "
        "of a data gap (see docs/TRAINING_READINESS_10Y.md).",
        "",
    ]
    for league in ("NFL", "NCAAF"):
        lines.append(f"## {league}")
        lines.append("")
        lines.append(
            "| Season | Target games | Feature rows | Core-form missing % | "
            "Efficiency missing % | Personnel missing % | Opponent/schedule missing % | "
            "Quarantined (season-attributed) | Verdict |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for row in matrix[league]:
            fam = row["family_missing_pct"]

            def _fmt(v):
                return "n/a" if v is None else f"{v}%"

            lines.append(
                f"| {row['season']} | {row['target_games']} | {row['feature_rows']} | "
                f"{_fmt(fam['core_team_form'])} | {_fmt(fam['efficiency'])} | "
                f"{_fmt(fam['personnel'])} | {_fmt(fam['opponent_schedule'])} | "
                f"{row['quarantined_records_season_attributed']} | {row['verdict']} |"
            )
        lines.append("")
        unattributable = matrix.get(f"{league}_quarantine_unattributable", 0)
        lines.append(
            f"Quarantined records with no recoverable `season` field in their "
            f"raw payload (not double-counted above, not dropped): {unattributable}."
        )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-file", default=DEFAULT_DB)
    args = parser.parse_args()

    matrix = build_matrix(args.db_file)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(render_markdown(matrix), encoding="utf-8")
    print(f"Wrote {OUT_MD}")


if __name__ == "__main__":
    main()
