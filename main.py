from __future__ import annotations

import logging
import uuid

from config import load_config
from database import (
    get_diagnostics_df,
    get_signal_report_df,
    init_db,
    insert_line_snapshots,
    insert_scan_log,
    insert_signals,
)
from hq_sync import sync_hq_if_configured
from odds_api import fetch_odds_for_sport
from signals import (
    build_best_line_rows_for_game,
    classify_signal,
    keep_best_one_side_per_market,
    rank_signal_rows,
    utc_now_iso,
)

import pandas as pd

from prediction_ledger import record_predictions


def save_excel_report(output_file: str, signal_df: pd.DataFrame, diagnostics_df: pd.DataFrame | None) -> None:
    signal_export = signal_df.copy()

    if signal_export.empty:
        signal_export = pd.DataFrame(columns=[
            "Sport", "Game", "Market", "Selection", "Point", "Odds",
            "Implied %", "Fair %", "Edge %", "Book", "Start Time",
            "Snapshot Time", "Tier", "Rank", "Prev Odds", "Open Odds",
            "Move From Prev", "Move From Open", "CLV Odds", "CLV Edge %",
            "Result", "PnL Units", "Notes",
        ])
        logging.info("No WATCH or BET signals found. Writing empty report.")

    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        signal_export.to_excel(writer, sheet_name="signals", index=False)

        ws = writer.sheets["signals"]
        ws.freeze_panes = "A2"

        for col in ws.columns:
            max_len = 0
            col_letter = col[0].column_letter
            for cell in col:
                val = "" if cell.value is None else str(cell.value)
                max_len = max(max_len, len(val))
            ws.column_dimensions[col_letter].width = min(max_len + 2, 28)

        if diagnostics_df is not None:
            diagnostics_df.to_excel(writer, sheet_name="diagnostics", index=False)
            dws = writer.sheets["diagnostics"]
            dws.freeze_panes = "A2"

            for col in dws.columns:
                max_len = 0
                col_letter = col[0].column_letter
                for cell in col:
                    val = "" if cell.value is None else str(cell.value)
                    max_len = max(max_len, len(val))
                dws.column_dimensions[col_letter].width = min(max_len + 2, 28)

    logging.info("Saved %s rows to %s", len(signal_df), output_file)


def build_signal_rows(snapshot_rows: list[dict], keep_one_side_per_market: bool, cfg) -> list[dict]:
    candidate_rows = [r for r in snapshot_rows if r["signal_tier"] in ("WATCH", "BET")]

    if keep_one_side_per_market:
        candidate_rows = keep_best_one_side_per_market(candidate_rows)

    candidate_rows = rank_signal_rows(candidate_rows, cfg)
    candidate_rows = candidate_rows[:cfg.max_report_rows]

    signals = []
    for row in candidate_rows:
        notes = []
        if row.get("move_from_open") is not None:
            notes.append(f"MoveOpen={row['move_from_open']}")
        if row.get("move_from_prev") is not None:
            notes.append(f"MovePrev={row['move_from_prev']}")

        signals.append({
            "signal_id": str(uuid.uuid4()),
            "scan_id": row["scan_id"],
            "snapshot_id": row["id"],
            "snapshot_time": row["snapshot_time"],
            "sport": row["sport"],
            "event_id": row["event_id"],
            "provider_event_id": row.get("provider_event_id"),
            "commence_time": row["commence_time"],
            "home_team": row.get("home_team"),
            "away_team": row.get("away_team"),
            "game": f"{row['away_team']} @ {row['home_team']}",
            "market": row["market"],
            "selection": row["outcome_name"],
            "point": row["point"],
            "bookmaker": row["bookmaker"],
            "odds": row["odds"],
            "implied_prob": row["implied_prob"],
            "consensus_prob": row["consensus_prob"],
            "model_probability": row["consensus_prob"],
            "market_probability": row["implied_prob"],
            "edge_pct": row["edge_pct"],
            "signal_tier": row["signal_tier"],
            "signal_rank": row["signal_rank"],
            "prev_odds": row["prev_odds"],
            "open_odds": row["open_odds"],
            "move_from_prev": row["move_from_prev"],
            "move_from_open": row["move_from_open"],
            "clv_odds": None,
            "clv_edge_pct": None,
            "result": None,
            "pnl_units": None,
            "notes": " | ".join(notes) if notes else None,
        })

    return signals


def main() -> None:
    cfg = load_config()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(cfg.log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )

    init_db(cfg.db_file)

    scan_id = str(uuid.uuid4())
    all_best_line_rows: list[dict] = []
    total_games = 0

    for sport in cfg.sports:
        logging.info("Scanning %s...", sport)
        games = fetch_odds_for_sport(sport, cfg)
        if not games:
            continue

        total_games += len(games)

        for game in games:
            rows = build_best_line_rows_for_game(game, sport, cfg)
            all_best_line_rows.extend(rows)

    snapshot_rows = insert_line_snapshots(cfg.db_file, scan_id, all_best_line_rows)

    for row in snapshot_rows:
        row["scan_id"] = scan_id
        row["signal_tier"] = classify_signal(row["edge_pct"], cfg)

    signal_rows = build_signal_rows(snapshot_rows, cfg.keep_one_side_per_market, cfg)
    total_signal_rows = insert_signals(cfg.db_file, scan_id, signal_rows)
    new_predictions, repeat_observations = record_predictions(cfg.db_file, signal_rows)
    logging.info(
        "Prediction ledger | new=%s | repeat_observations=%s",
        new_predictions,
        repeat_observations,
    )

    signal_df = get_signal_report_df(cfg.db_file, scan_id, cfg.max_report_rows)
    diagnostics_df = get_diagnostics_df(cfg.db_file, scan_id) if cfg.save_diagnostics_sheet else None

    save_excel_report(cfg.output_file, signal_df, diagnostics_df)

    insert_scan_log(
        cfg.db_file,
        scan_id,
        utc_now_iso(),
        ",".join(cfg.sports),
        total_games,
        len(snapshot_rows),
        total_signal_rows,
    )

    sync_hq_if_configured(cfg.db_file)

    logging.info(
        "Done | games=%s | snapshot_rows=%s | report_rows=%s",
        total_games,
        len(snapshot_rows),
        total_signal_rows,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.critical("Fatal error: %s", exc, exc_info=True)
        raise