"""Append-only experiment log for walk-forward model training runs. Mirrors
the dataclass+writer pattern already used by training_manifest.py and
data_pipeline/dataset_snapshot.py. One JSON object per line
(data/experiments/<league>_walk_forward_log.jsonl), tracked in git as a
result artifact (same treatment as data/manifests/ and data/audit/)."""
from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG_DIR = Path("data") / "experiments"


@dataclass(frozen=True)
class ExperimentRecord:
    experiment_id: str
    recorded_at: str
    league: str
    dataset_manifest_id: str
    dataset_manifest_path: str
    feature_set_version: str
    model_name: str
    model_config: dict
    train_seasons: list[int]
    eval_season: int
    random_seed: int | None
    git_commit_sha: str | None
    metrics: dict

    def to_dict(self) -> dict:
        return asdict(self)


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


def build_record(
    *, league: str, dataset_manifest_id: str, dataset_manifest_path: str,
    feature_set_version: str, model_name: str, model_config: dict,
    train_seasons: list[int], eval_season: int, random_seed: int | None,
    metrics: dict, repo_root: str | Path = ".",
) -> ExperimentRecord:
    return ExperimentRecord(
        experiment_id=str(uuid.uuid4()), recorded_at=_utc_now(), league=league,
        dataset_manifest_id=dataset_manifest_id, dataset_manifest_path=dataset_manifest_path,
        feature_set_version=feature_set_version, model_name=model_name, model_config=model_config,
        train_seasons=train_seasons, eval_season=eval_season, random_seed=random_seed,
        git_commit_sha=_git_commit_sha(repo_root), metrics=metrics,
    )


def append_record(record: ExperimentRecord, log_dir: str | Path = DEFAULT_LOG_DIR) -> Path:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"{record.league.lower()}_walk_forward_log.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record.to_dict(), sort_keys=True) + "\n")
    return path


def read_records(league: str, log_dir: str | Path = DEFAULT_LOG_DIR) -> list[dict]:
    path = Path(log_dir) / f"{league.lower()}_walk_forward_log.jsonl"
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
