from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class DatasetSpec:
    league: str
    target: str
    required_fields: tuple[str, ...]
    time_fields: tuple[str, ...]


FOOTBALL_DATASETS = {
    "NFL": DatasetSpec(
        league="NFL",
        target="home_win",
        required_fields=(
            "event_id", "season", "week", "commence_time", "home_team", "away_team",
            "home_score", "away_score", "is_final",
        ),
        time_fields=("commence_time", "source_published_at", "observed_at", "retrieved_at"),
    ),
    "NCAAF": DatasetSpec(
        league="NCAAF",
        target="home_win",
        required_fields=(
            "event_id", "season", "week", "commence_time", "home_team", "away_team",
            "home_score", "away_score", "is_final",
        ),
        time_fields=("commence_time", "source_published_at", "observed_at", "retrieved_at"),
    ),
}


LEAKAGE_RULES = (
    "Every feature row must carry data_cutoff_at.",
    "A source observation is eligible only when observed_at <= data_cutoff_at.",
    "Final scores, postgame stats, and future ratings must never enter pregame features.",
    "Sportsbook odds are evaluation/market-comparison inputs, not football model features.",
    "Train/validation/test splits are chronological, never random across future seasons.",
)

POINT_IN_TIME_POLICY_VERSION = "football-pit-v1"

TARGET_SEASON_MIN = 2016
TARGET_SEASON_MAX = 2025


def describe() -> str:
    leagues = ", ".join(FOOTBALL_DATASETS)
    return f"Football training manifest ready: {leagues}; leakage rules={len(LEAKAGE_RULES)}"


@dataclass(frozen=True)
class LeagueDatasetManifest:
    """A frozen, reproducible fingerprint of exactly what data a training run
    for one league would be built from -- not model output, an input
    manifest. Priority 8 of docs/TRAINING_READINESS_10Y.md."""

    manifest_id: str
    dataset_version: str
    league: str
    generated_at: str
    included_seasons: list[int]
    excluded_seasons_in_source: list[int]
    feature_set_version: str
    canonical_schema_version: int
    source_provenance: list[dict]
    row_count: int
    feature_list: list[str]
    missingness_summary: dict[str, float]
    quarantine_count: int
    point_in_time_policy_version: str
    git_commit_sha: str | None

    def to_dict(self) -> dict:
        return {
            "manifest_id": self.manifest_id,
            "dataset_version": self.dataset_version,
            "league": self.league,
            "generated_at": self.generated_at,
            "included_seasons": self.included_seasons,
            "excluded_seasons_in_source": self.excluded_seasons_in_source,
            "feature_set_version": self.feature_set_version,
            "canonical_schema_version": self.canonical_schema_version,
            "source_provenance": self.source_provenance,
            "row_count": self.row_count,
            "feature_list": self.feature_list,
            "missingness_summary": self.missingness_summary,
            "quarantine_count": self.quarantine_count,
            "point_in_time_policy_version": self.point_in_time_policy_version,
            "git_commit_sha": self.git_commit_sha,
        }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git_commit_sha(repo_root: str | Path = ".") -> str | None:
    import subprocess
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(repo_root),
            capture_output=True, text=True, timeout=10,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def build_league_manifest(
    db_file: str, *, league: str, dataset_version: str, repo_root: str | Path = ".",
) -> LeagueDatasetManifest:
    from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION, applicable_features

    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row

        all_seasons = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT season FROM games WHERE league_id = ? ORDER BY season", (league,)
            )
        ]
        included_seasons = [s for s in all_seasons if TARGET_SEASON_MIN <= s <= TARGET_SEASON_MAX]
        excluded_seasons = [s for s in all_seasons if s not in included_seasons]

        schema_version_row = conn.execute("SELECT MAX(version) FROM normalization_migrations").fetchone()
        canonical_schema_version = schema_version_row[0] if schema_version_row and schema_version_row[0] is not None else 0

        source_provenance = [
            dict(r) for r in conn.execute(
                "SELECT raw_source_file_id, source, source_url, league, dataset_type, sha256, trust_status, retrieved_at "
                "FROM raw_source_files WHERE league = ? ORDER BY dataset_type, retrieved_at",
                (league,),
            )
        ]

        row_count = conn.execute(
            """
            SELECT COUNT(*) FROM feature_store
            WHERE league_id = ? AND feature_set_version = ? AND feature_name NOT LIKE '%__missing_reason'
            """,
            (league, FEATURE_SET_VERSION),
        ).fetchone()[0]

        quarantine_count = conn.execute(
            "SELECT COUNT(*) FROM quarantine WHERE league = ?", (league,)
        ).fetchone()[0]

        feature_list = sorted(fd.feature_name for fd in applicable_features(league))

        missingness_summary: dict[str, float] = {}
        for name in feature_list:
            row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN feature_value IS NULL THEN 1 ELSE 0 END),
                    COUNT(*)
                FROM feature_store
                WHERE league_id = ? AND feature_set_version = ? AND feature_name = ?
                """,
                (league, FEATURE_SET_VERSION, name),
            ).fetchone()
            missing, total = row
            missingness_summary[name] = round(100.0 * missing / total, 2) if total else None

    return LeagueDatasetManifest(
        manifest_id=str(uuid.uuid4()),
        dataset_version=dataset_version,
        league=league,
        generated_at=_utc_now(),
        included_seasons=included_seasons,
        excluded_seasons_in_source=excluded_seasons,
        feature_set_version=FEATURE_SET_VERSION,
        canonical_schema_version=canonical_schema_version,
        source_provenance=source_provenance,
        row_count=row_count,
        feature_list=feature_list,
        missingness_summary=missingness_summary,
        quarantine_count=quarantine_count,
        point_in_time_policy_version=POINT_IN_TIME_POLICY_VERSION,
        git_commit_sha=_git_commit_sha(repo_root),
    )


def write_league_manifest(manifest: LeagueDatasetManifest, out_dir: str | Path = "data/manifests") -> Path:
    out_path = Path(out_dir) / f"football_{manifest.dataset_version}_{manifest.league.lower()}_2016_2025.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
    return out_path
