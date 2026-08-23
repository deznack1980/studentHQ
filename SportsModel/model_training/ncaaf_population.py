"""NCAAF FBS-modeling-scope policy (population-correction phase).

SportsModel's NCAAF predictive product is FBS-focused: a game is
model-eligible only when BOTH participating teams are classified "fbs" for
that specific season. Classification comes from
`data/manifests/ncaaf_team_division_by_season.json`
(`build_ncaaf_team_classification.py`), itself sourced only from CFBD's own
`home_division`/`away_division` fields in the already-ingested raw schedule
files -- never inferred from team names, never fabricated.

This module is entirely separate from `dataset.py`'s `FeatureMatrix`
loading path: it reads `games` independently (read-only, for
home_team_id/away_team_id only) and applies a boolean eligibility mask to an
already-built FeatureMatrix. `dataset.py` itself is not modified by this
module and NFL is never touched -- this file is imported only by NCAAF-
specific tooling.

Point-in-time safety: a team's classification for season N comes only from
season N's own entry in the classification manifest (itself built only from
season N's own raw file) -- never from "current" or any other season's
membership. See `TeamDivisionClassification.division_of`.
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .dataset import REGULAR_SEASON_TYPE, FeatureMatrix

DEFAULT_CLASSIFICATION_PATH = Path("data") / "manifests" / "ncaaf_team_division_by_season.json"

ELIGIBLE = "eligible"
EXCLUDED_FBS_VS_FCS = "fbs_vs_fcs"
EXCLUDED_FCS_VS_FCS = "fcs_vs_fcs"
EXCLUDED_NON_FBS = "non_fbs"  # neither side FBS, and not an fcs-vs-fcs pairing (ii/iii involved on at least one side)
EXCLUDED_UNKNOWN = "unknown_classification"
EXCLUDED_OTHER = "other"  # reserved catch-all; should never actually fire given the partition below


class ClassificationLoadError(Exception):
    """Raised when the NCAAF division classification manifest can't be loaded."""


@dataclass(frozen=True)
class TeamDivisionClassification:
    manifest_id: str
    manifest_path: str
    by_season: dict[int, dict[str, str]]  # season -> team_id -> division ("fbs"/"fcs"/"ii"/"iii"/"unknown"/"conflict")

    def division_of(self, season: int, team_id: str) -> str:
        """The team's division for that exact season only -- never falls
        back to another season. A "conflict" record (the source disagreed
        with itself within one season -- never observed in practice, but
        handled defensively) is treated as unknown, not guessed."""
        division = self.by_season.get(int(season), {}).get(team_id, "unknown")
        return "unknown" if division == "conflict" else division


def load_classification(path: str | Path = DEFAULT_CLASSIFICATION_PATH) -> TeamDivisionClassification:
    path = Path(path)
    if not path.exists():
        raise ClassificationLoadError(
            f"No NCAAF division classification manifest at {path} -- run "
            "build_ncaaf_team_classification.py first."
        )
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    by_season = {int(season): teams for season, teams in data["classification_by_season"].items()}
    return TeamDivisionClassification(manifest_id=data["manifest_id"], manifest_path=str(path), by_season=by_season)


def classify_game_eligibility(season: int, home_team_id: str, away_team_id: str, classification: TeamDivisionClassification) -> str:
    """Returns ELIGIBLE or one of the EXCLUDED_* reason constants -- a game
    is ELIGIBLE only when both teams are classified "fbs" for that exact
    season (the preferred policy: FBS vs FBS only)."""
    home_div = classification.division_of(season, home_team_id)
    away_div = classification.division_of(season, away_team_id)

    if home_div == "unknown" or away_div == "unknown":
        return EXCLUDED_UNKNOWN
    if home_div == "fbs" and away_div == "fbs":
        return ELIGIBLE
    if {home_div, away_div} == {"fbs", "fcs"}:
        return EXCLUDED_FBS_VS_FCS
    if home_div == "fcs" and away_div == "fcs":
        return EXCLUDED_FCS_VS_FCS
    if home_div != "fbs" and away_div != "fbs":
        return EXCLUDED_NON_FBS
    return EXCLUDED_OTHER  # e.g. fbs vs ii/iii -- not one of the two specifically-named buckets above


def _load_game_teams(db_file: str, league: str, seasons: tuple[int, ...]) -> pd.DataFrame:
    """Read-only: game_id -> season, home_team_id, away_team_id for the
    given seasons/league. Independent of dataset.py's FeatureMatrix
    construction; used only to cross-reference eligibility."""
    placeholders = ",".join("?" for _ in seasons)
    with closing(sqlite3.connect(db_file)) as conn:
        games = pd.read_sql_query(
            f"""
            SELECT game_id, season, home_team_id, away_team_id
            FROM games
            WHERE league_id = ? AND season IN ({placeholders}) AND season_type = ?
            """,
            conn, params=(league, *seasons, REGULAR_SEASON_TYPE[league]),
        )
    return games.set_index("game_id")


def filter_to_fbs_universe(fm: FeatureMatrix, db_file: str, classification: TeamDivisionClassification) -> tuple[FeatureMatrix, dict]:
    """Returns (filtered_fm, exclusion_report). filtered_fm keeps only rows
    where classify_game_eligibility(...) == ELIGIBLE; exclusion_report
    breaks down every excluded row by reason, plus totals."""
    seasons = tuple(sorted(int(s) for s in fm.meta["season"].unique()))
    game_teams = _load_game_teams(db_file, fm.league, seasons).reindex(fm.meta.index)

    reasons = [
        classify_game_eligibility(int(season), home, away, classification)
        for season, home, away in zip(fm.meta["season"], game_teams["home_team_id"], game_teams["away_team_id"])
    ]
    reasons = pd.Series(reasons, index=fm.meta.index, name="eligibility_reason")
    eligible_mask = reasons == ELIGIBLE

    filtered = FeatureMatrix(
        manifest_id=fm.manifest_id, manifest_path=fm.manifest_path, league=fm.league,
        feature_set_version=fm.feature_set_version, feature_names=fm.feature_names,
        X=fm.X.loc[eligible_mask], y=fm.y.loc[eligible_mask], meta=fm.meta.loc[eligible_mask],
    )

    excluded_reasons = reasons[~eligible_mask]
    by_reason = Counter(excluded_reasons.tolist())
    by_season_reason: dict[int, dict[str, int]] = {}
    for season in seasons:
        season_mask = fm.meta["season"] == season
        season_reasons = reasons[season_mask]
        by_season_reason[season] = {
            "total": int(season_mask.sum()),
            "eligible": int((season_reasons == ELIGIBLE).sum()),
            **{r: int((season_reasons == r).sum()) for r in season_reasons.unique() if r != ELIGIBLE},
        }

    exclusion_report = {
        "total_input_games": int(len(fm.X)),
        "eligible_games": int(eligible_mask.sum()),
        "excluded_games": int((~eligible_mask).sum()),
        "excluded_by_reason": dict(by_reason),
        "by_season": by_season_reason,
    }
    return filtered, exclusion_report
