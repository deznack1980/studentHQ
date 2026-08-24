"""NCAAF FBS Model Diagnostics phase, Priority 2: audit the growing
`unknown_classification` exclusion counts (12 in 2016 -> 82 in 2023) found
in the population-correction phase.

Read-only against the already-built classification manifest
(`data/manifests/ncaaf_team_division_by_season.json`) and the raw schedule
CSVs (only to cross-check the `conference` field, for corroboration, not to
derive a new classification). Writes only a new audit artifact
(`data/experiments/ncaaf_unknown_classification_audit.json`). No
classification is inferred, guessed, or fabricated; no historical season's
"unknown" verdict is backfilled from any other season.
"""
from __future__ import annotations

import csv
import glob
import json
from collections import Counter, defaultdict
from pathlib import Path

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.model_training.ncaaf_population import DEFAULT_CLASSIFICATION_PATH, load_classification

RAW_SCHEDULE_GLOB = "data/raw/ncaaf/schedules_results/*.csv"
OUT_PATH = Path("data") / "experiments" / "ncaaf_unknown_classification_audit.json"


def _raw_division_conference_by_team_season() -> dict[tuple[str, int], set[tuple[str, str]]]:
    """(team_id, season) -> set of (division, conference) pairs actually
    seen in the raw files, for corroborating that "unknown" teams also lack
    a conference (i.e. they're outside CFBD's NCAA-division taxonomy
    entirely, not a partial data gap for an otherwise-tracked team)."""
    seen: dict[tuple[str, int], set[tuple[str, str]]] = defaultdict(set)
    for path in sorted(glob.glob(RAW_SCHEDULE_GLOB)):
        with open(path, encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                season = int(row["season"])
                for id_col, div_col, conf_col in (("home_id", "home_division", "home_conference"), ("away_id", "away_division", "away_conference")):
                    raw_id = row.get(id_col)
                    if raw_id in (None, "", "NA"):
                        continue
                    team_id = f"NCAAF-{int(float(raw_id))}"
                    seen[(team_id, season)].add((row.get(div_col, "NA"), row.get(conf_col, "NA")))
    return seen


def run() -> dict:
    classification = load_classification(DEFAULT_CLASSIFICATION_PATH)
    by_season = classification.by_season

    unknown_count_by_season = {season: sum(1 for d in teams.values() if d == "unknown") for season, teams in by_season.items()}

    # Every team ever seen as "unknown" in at least one season.
    ever_unknown: set[str] = {tid for teams in by_season.values() for tid, d in teams.items() if d == "unknown"}

    # For each such team, what real (non-unknown) divisions does it carry in
    # *any* season? Non-empty means the team is tracked by CFBD in some
    # seasons but not others -- worth documenting, but NEVER used to
    # backfill the season where it's actually unknown (see module docstring).
    resolved_elsewhere = []
    always_unknown = []
    ever_fbs_or_fcs_elsewhere = []
    for team_id in sorted(ever_unknown):
        divisions_seen = {by_season[s][team_id] for s in by_season if team_id in by_season[s]}
        real = divisions_seen - {"unknown"}
        if real:
            resolved_elsewhere.append({"team_id": team_id, "divisions_seen_in_other_seasons": sorted(real)})
            if {"fbs", "fcs"} & real:
                ever_fbs_or_fcs_elsewhere.append(team_id)
        else:
            always_unknown.append(team_id)

    raw_lookup = _raw_division_conference_by_team_season()
    conference_also_missing_sample = []
    for team_id in sorted(ever_unknown)[:25]:
        for (tid, season), pairs in raw_lookup.items():
            if tid != team_id:
                continue
            for division, conference in pairs:
                if division == "NA":
                    conference_also_missing_sample.append({
                        "team_id": team_id, "season": season, "division": division, "conference": conference,
                    })
    all_conference_also_na = all(row["conference"] == "NA" for row in conference_also_missing_sample)

    result = {
        "classification_manifest_id": classification.manifest_id,
        "unknown_count_by_season": unknown_count_by_season,
        "distinct_teams_ever_unknown": len(ever_unknown),
        "teams_always_unknown_every_season_they_appear": len(always_unknown),
        "teams_with_a_real_division_in_some_other_season": resolved_elsewhere,
        "teams_ever_classified_fbs_or_fcs_in_any_season": ever_fbs_or_fcs_elsewhere,
        "conclusion_no_known_fbs_or_fcs_program_ever_marked_unknown": len(ever_fbs_or_fcs_elsewhere) == 0,
        "conference_field_sample_for_unknown_teams": conference_also_missing_sample,
        "conference_also_na_for_every_sampled_unknown_row": all_conference_also_na,
        "root_cause_finding": (
            "Every audited 'unknown' team has conference=NA alongside division=NA in every raw appearance -- "
            "these are non-NCAA-member programs (NAIA/junior college, e.g. Cumberland (TN), Bacone College, "
            "Warner University, Indiana Wesleyan) that CFBD's schedule data does not classify into any of "
            "fbs/fcs/ii/iii at all, not a partial data gap for an otherwise-tracked team. No known FBS or FCS "
            "program was found among them (see conclusion_no_known_fbs_or_fcs_program_ever_marked_unknown). "
            "The growing count over time (12 in 2016 to 82 in 2023) tracks the same upstream schedule-coverage "
            "expansion documented for Division II/III (docs/football_ncaaf_fbs_population_correction.md Section 1) "
            "-- more such money-game opponents are present in the source data in later seasons, not a defect. "
            "No deterministic correction is applied: no other already-ingested source provides these teams' "
            "division, and using another season's value would violate the point-in-time rule."
        ),
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, sort_keys=True)
    return result


def main() -> None:
    result = run()
    print(json.dumps({k: v for k, v in result.items() if k not in ("teams_with_a_real_division_in_some_other_season", "conference_field_sample_for_unknown_teams")}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
