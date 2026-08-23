from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

LEAKAGE_KEYWORDS = (
    "odds", "spread", "moneyline", "favorite", "over_under", "total_line",
    "closing", "close_", "final_score", "postgame", "post_game", "result",
    "outcome", "line_movement", "implied_prob", "vig", "payout", "cover",
    "post_win_prob",
)

TIMESTAMP_CANDIDATES = (
    "commence_time", "schedule_date", "game_date", "kickoff", "observed_at",
    "retrieved_at", "source_published_at", "date", "updated_at", "game_datetime",
    "gameday", "gametime", "start_date",
)

TEAM_COLUMN_CANDIDATES = (
    "home_team", "away_team", "team_home", "team_away", "team", "team_favorite_id",
)

TARGET_CANDIDATES = (
    "home_score", "away_score", "score_home", "score_away", "home_win", "winner", "result",
    "home_points", "away_points",
)

SEASON_COLUMN_CANDIDATES = ("season", "schedule_season", "year")


def _find_columns(columns: list[str], candidates: tuple[str, ...]) -> list[str]:
    lower = {str(c).lower(): c for c in columns}
    return [lower[c] for c in candidates if c in lower]


@dataclass
class DatasetAuditReport:
    dataset_source: str
    source_url: str
    league: str
    dataset_type: str
    row_count: int
    column_count: int
    columns: dict[str, str]
    missingness_pct: dict[str, float]
    duplicate_row_count: int
    seasons_covered: list[Any]
    timestamp_columns_found: list[str]
    target_columns_found: list[str]
    potential_leakage_columns: list[str]
    team_columns_found: list[str]
    team_name_samples: dict[str, list[str]]
    team_name_anomalies: dict[str, list[str]]
    trust_status: str
    trust_notes: str | None
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_markdown(self) -> str:
        lines = [
            f"# Dataset audit: {self.league} / {self.dataset_type}",
            "",
            f"- Source: {self.dataset_source}",
            f"- Source URL: {self.source_url}",
            f"- Trust status: **{self.trust_status}**",
            f"- Generated at: {self.generated_at}",
            f"- Rows: {self.row_count}",
            f"- Columns: {self.column_count}",
            f"- Duplicate rows: {self.duplicate_row_count}",
            f"- Seasons covered: {self.seasons_covered if self.seasons_covered else 'NOT FOUND'}",
            f"- Timestamp columns found: {self.timestamp_columns_found or 'NONE'}",
            f"- Target columns found: {self.target_columns_found or 'NONE'}",
            "",
        ]
        if self.trust_notes:
            lines += ["## Trust notes", "", self.trust_notes, ""]
        if self.potential_leakage_columns:
            lines += [
                "## POTENTIAL LEAKAGE COLUMNS",
                "",
                "These columns must never be used as independent-model features. "
                "They may only be joined after model probabilities exist, for "
                "market comparison / edge / CLV / ROI evaluation.",
                "",
            ]
            lines += [f"- `{c}`" for c in self.potential_leakage_columns]
            lines.append("")
        lines += ["## Columns (dtype, missingness %)", "", "| column | dtype | missing % |", "| --- | --- | --- |"]
        for col, dtype in self.columns.items():
            lines.append(f"| {col} | {dtype} | {self.missingness_pct.get(col, 0.0)} |")
        lines.append("")
        if self.team_columns_found:
            lines += ["## Team-name samples", ""]
            for col in self.team_columns_found:
                samples = ", ".join(self.team_name_samples.get(col, [])[:15])
                lines.append(f"- `{col}`: {samples}")
                anomalies = self.team_name_anomalies.get(col) or []
                for a in anomalies:
                    lines.append(f"  - ANOMALY: {a}")
            lines.append("")
        return "\n".join(lines)


def audit_dataframe(
    df: pd.DataFrame,
    *,
    dataset_source: str,
    source_url: str,
    league: str,
    dataset_type: str,
    trust_status: str = "unverified",
    trust_notes: str | None = None,
) -> DatasetAuditReport:
    """Compute the required dataset audit metrics for one raw ingested table.

    Never raises on a malformed/empty frame -- an audit report describing the
    problem is more useful than a crash, since this runs on untrusted external
    data by design (see data/sources.yaml).
    """
    columns = list(df.columns.astype(str))
    dtypes = {c: str(df[c].dtype) for c in columns}
    missingness = {
        c: (round(float(df[c].isna().mean() * 100), 2) if len(df) else 100.0)
        for c in columns
    }
    duplicate_row_count = int(df.duplicated().sum())

    season_cols = _find_columns(columns, SEASON_COLUMN_CANDIDATES)
    seasons_covered: list[Any] = []
    if season_cols:
        try:
            seasons_covered = sorted(df[season_cols[0]].dropna().unique().tolist())
        except TypeError:
            seasons_covered = sorted(df[season_cols[0]].dropna().astype(str).unique().tolist())

    timestamp_cols = _find_columns(columns, TIMESTAMP_CANDIDATES)
    target_cols = _find_columns(columns, TARGET_CANDIDATES)
    leakage_cols = [c for c in columns if any(k in c.lower() for k in LEAKAGE_KEYWORDS)]
    team_cols = _find_columns(columns, TEAM_COLUMN_CANDIDATES)

    team_samples: dict[str, list[str]] = {}
    team_anomalies: dict[str, list[str]] = {}
    for col in team_cols:
        values = df[col].dropna().astype(str)
        uniques = sorted(values.unique().tolist())
        team_samples[col] = uniques[:25]
        seen_by_key: dict[str, str] = {}
        anomalies: list[str] = []
        for v in uniques:
            key = v.strip().lower()
            if v != v.strip():
                anomalies.append(f"{v!r} has leading/trailing whitespace")
            if key in seen_by_key and seen_by_key[key] != v:
                anomalies.append(f"{seen_by_key[key]!r} vs {v!r} look like the same team")
            else:
                seen_by_key[key] = v
        team_anomalies[col] = anomalies

    return DatasetAuditReport(
        dataset_source=dataset_source,
        source_url=source_url,
        league=league.upper(),
        dataset_type=dataset_type,
        row_count=len(df),
        column_count=len(columns),
        columns=dtypes,
        missingness_pct=missingness,
        duplicate_row_count=duplicate_row_count,
        seasons_covered=seasons_covered,
        timestamp_columns_found=timestamp_cols,
        target_columns_found=target_cols,
        potential_leakage_columns=leakage_cols,
        team_columns_found=team_cols,
        team_name_samples=team_samples,
        team_name_anomalies=team_anomalies,
        trust_status=trust_status,
        trust_notes=trust_notes,
    )


def write_audit_report(
    report: DatasetAuditReport, *, data_root: str | Path = "data"
) -> tuple[Path, Path]:
    out_dir = Path(data_root) / "audit" / report.league.lower()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = report.generated_at.replace(":", "").replace("-", "").split(".")[0]
    base = f"{report.dataset_type}__{stamp}"
    json_path = out_dir / f"{base}.json"
    md_path = out_dir / f"{base}.md"
    json_path.write_text(json.dumps(report.to_dict(), indent=2, default=str, sort_keys=True), encoding="utf-8")
    md_path.write_text(report.to_markdown(), encoding="utf-8")
    return json_path, md_path
