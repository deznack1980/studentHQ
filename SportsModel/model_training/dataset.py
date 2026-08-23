"""Load the frozen Football Feature Set v1 into a game-level, home-minus-away
feature matrix for walk-forward training. Enforces three hard rules:

1. The frozen manifest (data/manifests/football_v1_<league>_2016_2025.json)
   is the fixed dataset contract -- if the live feature_store no longer
   matches it (row count, canonical schema version), loading refuses rather
   than silently training on drifted data.
2. Season 2024 (the final holdout) can never be loaded except by a caller
   that explicitly passes allow_holdout=True -- nothing in this phase's
   code does that.
3. Missing feature values are never fabricated as zero -- they stay NaN
   and flow into whichever model-specific handling (imputation +
   missingness indicator, or native NaN support) the caller chooses.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from sportsmodel.data_pipeline.features import FEATURE_SET_VERSION, applicable_features

DEFAULT_DB = "data/normalized/football.db"
MANIFEST_DIR = Path("data") / "manifests"

DEVELOPMENT_SEASONS = tuple(range(2016, 2024))  # 2016-2023 inclusive
VALIDATION_SEASON = 2023
FINAL_HOLDOUT_SEASON = 2024
RESERVED_SEASON = 2025

# Each league's raw source uses its own native season_type vocabulary, passed
# through normalization unmapped: nflverse uses "REG" (postseason rounds get
# their own codes: WC/DIV/CON/SB), cfbfastR uses "regular"/"postseason". This
# maps league -> the token that means "regular season" in `games.season_type`
# for that league, so a single query can stay correct across leagues.
REGULAR_SEASON_TYPE: dict[str, str] = {"NFL": "REG", "NCAAF": "regular"}


class HoldoutProtectionError(Exception):
    """Raised when code tries to load the 2024 final holdout without the
    explicit, single-purpose override -- see FINAL_HOLDOUT_SEASON."""


class ManifestIntegrityError(Exception):
    """Raised when the live database no longer matches the frozen manifest
    this training run claims to be built from."""


@dataclass(frozen=True)
class FeatureMatrix:
    manifest_id: str
    manifest_path: str
    league: str
    feature_set_version: str
    feature_names: tuple[str, ...]
    X: pd.DataFrame          # index: game_id: home-minus-away diff per feature
    y: pd.Series             # index: game_id: 1 = home win, 0 = away win (ties excluded)
    meta: pd.DataFrame       # index: game_id: season, week, commence_time


def load_manifest(league: str, manifest_dir: str | Path = MANIFEST_DIR) -> dict:
    path = Path(manifest_dir) / f"football_v1_{league.lower()}_2016_2025.json"
    if not path.exists():
        raise ManifestIntegrityError(f"No frozen manifest at {path} -- run freeze_dataset_manifest.py first.")
    with path.open("r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    manifest["_path"] = str(path)
    return manifest


def verify_manifest_integrity(db_file: str, league: str, manifest: dict) -> None:
    with closing(sqlite3.connect(db_file)) as conn:
        live_row_count = conn.execute(
            """
            SELECT COUNT(*) FROM feature_store
            WHERE league_id = ? AND feature_set_version = ? AND feature_name NOT LIKE '%__missing_reason'
            """,
            (league, manifest["feature_set_version"]),
        ).fetchone()[0]
        live_schema_version = conn.execute("SELECT MAX(version) FROM normalization_migrations").fetchone()[0] or 0

    if live_row_count != manifest["row_count"]:
        raise ManifestIntegrityError(
            f"{league} feature_store has {live_row_count} rows but the frozen manifest "
            f"({manifest['_path']}) recorded {manifest['row_count']}. The underlying features "
            "were regenerated/altered without freezing a new manifest version -- refusing to "
            "train against drifted data. Re-run freeze_dataset_manifest.py to mint a new version "
            "if this widening was intentional."
        )
    if live_schema_version != manifest["canonical_schema_version"]:
        raise ManifestIntegrityError(
            f"{league} canonical schema version is {live_schema_version} but the frozen manifest "
            f"recorded {manifest['canonical_schema_version']}."
        )


def _parse_feature_value(value: str | None, value_type: str) -> float:
    if value is None or value_type == "null":
        return float("nan")
    if value_type == "bool":
        return 1.0 if value == "True" else 0.0
    if value_type in ("int", "float"):
        return float(value)
    return float("nan")  # str-typed feature values are never expected for this numeric registry


def _load_long_feature_rows(db_file: str, league: str, feature_set_version: str, seasons: tuple[int, ...]) -> pd.DataFrame:
    placeholders = ",".join("?" for _ in seasons)
    with closing(sqlite3.connect(db_file)) as conn:
        df = pd.read_sql_query(
            f"""
            SELECT fs.target_game_id AS game_id, fs.target_team_id AS team_id,
                   fs.feature_name, fs.feature_value, fs.feature_value_type
            FROM feature_store fs
            JOIN games g ON g.game_id = fs.target_game_id
            WHERE fs.league_id = ? AND fs.feature_set_version = ?
              AND g.season IN ({placeholders}) AND g.season_type = ?
              AND fs.feature_name NOT LIKE '%__missing_reason'
            """,
            conn, params=(league, feature_set_version, *seasons, REGULAR_SEASON_TYPE[league]),
        )
    return df


def _load_games(db_file: str, league: str, seasons: tuple[int, ...]) -> pd.DataFrame:
    placeholders = ",".join("?" for _ in seasons)
    with closing(sqlite3.connect(db_file)) as conn:
        games = pd.read_sql_query(
            f"""
            SELECT game_id, season, week, commence_time, home_team_id, away_team_id,
                   home_score, away_score
            FROM games
            WHERE league_id = ? AND season IN ({placeholders}) AND season_type = ?
            """,
            conn, params=(league, *seasons, REGULAR_SEASON_TYPE[league]),
        )
    return games


def build_feature_matrix(
    db_file: str, *, league: str, seasons: tuple[int, ...], manifest: dict,
) -> FeatureMatrix:
    """seasons must already be holdout-checked by the caller (load_development_matrix)."""
    feature_names = tuple(sorted(fd.feature_name for fd in applicable_features(league)))

    long_rows = _load_long_feature_rows(db_file, league, manifest["feature_set_version"], seasons)
    dup_check = long_rows.groupby(["game_id", "team_id", "feature_name"]).size()
    if (dup_check > 1).any():
        raise ManifestIntegrityError(
            "feature_store has duplicate (game, team, feature_name) rows for the requested "
            "seasons -- refusing to silently average them."
        )
    long_rows["value"] = [
        _parse_feature_value(v, t) for v, t in zip(long_rows["feature_value"], long_rows["feature_value_type"])
    ]
    wide = long_rows.pivot(index=["game_id", "team_id"], columns="feature_name", values="value")
    wide = wide.reindex(columns=feature_names)  # fixed, registry-authoritative column order

    games = _load_games(db_file, league, seasons)
    games = games[games["home_score"] != games["away_score"]].copy()  # ties excluded, not fabricated

    home = wide.reindex(pd.MultiIndex.from_frame(games[["game_id", "home_team_id"]].rename(columns={"home_team_id": "team_id"})))
    away = wide.reindex(pd.MultiIndex.from_frame(games[["game_id", "away_team_id"]].rename(columns={"away_team_id": "team_id"})))
    home.index = games["game_id"].values
    away.index = games["game_id"].values

    X = home[list(feature_names)] - away[list(feature_names)]
    y = pd.Series(
        (games["home_score"] > games["away_score"]).astype(int).values,
        index=games["game_id"].values, name="home_win",
    )
    meta = games.set_index("game_id")[["season", "week", "commence_time"]]

    return FeatureMatrix(
        manifest_id=manifest["manifest_id"], manifest_path=manifest["_path"], league=league,
        feature_set_version=manifest["feature_set_version"], feature_names=feature_names,
        X=X, y=y, meta=meta,
    )


def load_development_matrix(
    db_file: str = DEFAULT_DB, *, league: str, seasons: tuple[int, ...] | None = None,
    allow_holdout: bool = False,
) -> FeatureMatrix:
    """The only entry point training code should use. seasons defaults to
    the full development window (2016-2023); requesting 2024 without
    allow_holdout=True raises HoldoutProtectionError. Nothing in this
    phase's code passes allow_holdout=True."""
    if seasons is None:
        seasons = DEVELOPMENT_SEASONS + (RESERVED_SEASON,)  # 2025 loadable-but-unused, never 2024
    if FINAL_HOLDOUT_SEASON in seasons and not allow_holdout:
        raise HoldoutProtectionError(
            f"Season {FINAL_HOLDOUT_SEASON} is the final holdout and may not be loaded during "
            "development/validation. Pass allow_holdout=True explicitly if this is truly the "
            "authorized final holdout evaluation."
        )

    manifest = load_manifest(league)
    verify_manifest_integrity(db_file, league, manifest)
    return build_feature_matrix(db_file, league=league, seasons=seasons, manifest=manifest)
