from __future__ import annotations

import json
import sqlite3
import subprocess
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

CORE_ENTITY_TABLES = (
    "games", "players", "rosters", "plays", "player_game_stats",
    "team_game_stats", "snap_counts", "injuries", "depth_charts", "rankings",
)


@dataclass(frozen=True)
class DatasetSnapshot:
    snapshot_id: str
    dataset_version: str
    created_at: str
    leagues: list[str]
    seasons: dict[str, list[int]]
    feature_set_version: str
    canonical_schema_version: int
    source_provenance: list[dict]
    row_count: int
    quarantine_count: int
    cutoff_policy_version: str
    git_commit_sha: str | None

    def to_dict(self) -> dict:
        return {
            "snapshot_id": self.snapshot_id, "dataset_version": self.dataset_version,
            "created_at": self.created_at, "leagues": self.leagues, "seasons": self.seasons,
            "feature_set_version": self.feature_set_version,
            "canonical_schema_version": self.canonical_schema_version,
            "source_provenance": self.source_provenance, "row_count": self.row_count,
            "quarantine_count": self.quarantine_count,
            "cutoff_policy_version": self.cutoff_policy_version,
            "git_commit_sha": self.git_commit_sha,
        }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git_commit_sha(repo_root: str | Path = ".") -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(repo_root),
            capture_output=True, text=True, timeout=10,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def build_dataset_snapshot(
    db_file: str, *, dataset_version: str, feature_set_version: str,
    cutoff_policy_version: str, repo_root: str | Path = ".",
) -> DatasetSnapshot:
    """Assemble a reproducible manifest of exactly what data a training run
    would be built from -- not a prediction/feature output, a fingerprint of
    the inputs. A future model must be traceable back to one of these.
    """
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row

        leagues = [r[0] for r in conn.execute("SELECT DISTINCT league_id FROM games ORDER BY league_id")]
        seasons: dict[str, list[int]] = {}
        for league in leagues:
            seasons[league] = [
                r[0] for r in conn.execute(
                    "SELECT DISTINCT season FROM games WHERE league_id = ? ORDER BY season", (league,)
                )
            ]

        schema_version_row = conn.execute(
            "SELECT MAX(version) FROM normalization_migrations"
        ).fetchone()
        canonical_schema_version = schema_version_row[0] if schema_version_row and schema_version_row[0] is not None else 0

        source_provenance = [
            dict(r) for r in conn.execute(
                "SELECT raw_source_file_id, source, source_url, league, dataset_type, sha256, trust_status, retrieved_at "
                "FROM raw_source_files ORDER BY league, dataset_type"
            )
        ]

        row_count = sum(
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in CORE_ENTITY_TABLES
        )
        quarantine_count = conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0]

    return DatasetSnapshot(
        snapshot_id=str(uuid.uuid4()), dataset_version=dataset_version, created_at=_utc_now(),
        leagues=leagues, seasons=seasons, feature_set_version=feature_set_version,
        canonical_schema_version=canonical_schema_version, source_provenance=source_provenance,
        row_count=row_count, quarantine_count=quarantine_count,
        cutoff_policy_version=cutoff_policy_version, git_commit_sha=_git_commit_sha(repo_root),
    )


def write_dataset_snapshot(db_file: str, snapshot: DatasetSnapshot) -> str:
    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.execute(
            """
            INSERT INTO dataset_snapshots (
                snapshot_id, dataset_version, created_at, leagues_json, seasons_json,
                feature_set_version, canonical_schema_version, source_provenance_json,
                row_count, quarantine_count, cutoff_policy_version, git_commit_sha
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.snapshot_id, snapshot.dataset_version, snapshot.created_at,
                json.dumps(snapshot.leagues), json.dumps(snapshot.seasons),
                snapshot.feature_set_version, snapshot.canonical_schema_version,
                json.dumps(snapshot.source_provenance, default=str),
                snapshot.row_count, snapshot.quarantine_count,
                snapshot.cutoff_policy_version, snapshot.git_commit_sha,
            ),
        )
    return snapshot.snapshot_id
