from __future__ import annotations

import sqlite3
import uuid
from typing import List, Optional, Tuple

import pandas as pd

from sportsmodel_runtime import ensure_sportsmodel_package

ensure_sportsmodel_package()

from sportsmodel.migrations import apply_migrations


def init_db(db_file: str) -> None:
    with sqlite3.connect(db_file) as conn:
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS scans (
                scan_id TEXT PRIMARY KEY,
                run_time TEXT NOT NULL,
                sports_scanned TEXT,
                total_games INTEGER,
                total_best_line_rows INTEGER,
                total_signal_rows INTEGER
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS line_snapshots (
                id TEXT PRIMARY KEY,
                scan_id TEXT NOT NULL,
                snapshot_time TEXT NOT NULL,
                sport TEXT NOT NULL,
                event_id TEXT NOT NULL,
                commence_time TEXT,
                home_team TEXT,
                away_team TEXT,
                market TEXT,
                outcome_name TEXT,
                point REAL,
                bookmaker TEXT,
                odds INTEGER,
                implied_prob REAL,
                consensus_prob REAL,
                edge_pct REAL,
                signal_tier TEXT,
                prev_odds INTEGER,
                open_odds INTEGER,
                move_from_prev INTEGER,
                move_from_open INTEGER
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS signals (
                signal_id TEXT PRIMARY KEY,
                scan_id TEXT NOT NULL,
                snapshot_id TEXT NOT NULL,
                snapshot_time TEXT NOT NULL,
                sport TEXT NOT NULL,
                event_id TEXT NOT NULL,
                commence_time TEXT,
                game TEXT,
                market TEXT,
                selection TEXT,
                point REAL,
                bookmaker TEXT,
                odds INTEGER,
                implied_prob REAL,
                consensus_prob REAL,
                edge_pct REAL,
                signal_tier TEXT,
                signal_rank INTEGER,
                prev_odds INTEGER,
                open_odds INTEGER,
                move_from_prev INTEGER,
                move_from_open INTEGER,
                clv_odds INTEGER,
                clv_edge_pct REAL,
                result TEXT,
                pnl_units REAL,
                notes TEXT
            )
        """)

        conn.commit()

    apply_migrations(db_file)


def _point_match_sql(point: Optional[float]) -> Tuple[str, tuple]:
    if point is None:
        return "point IS NULL", ()
    return "point = ?", (point,)


def get_previous_and_open_odds(
    db_file: str,
    event_id: str,
    market: str,
    outcome_name: str,
    point: Optional[float],
) -> tuple[Optional[int], Optional[int]]:
    point_sql, point_params = _point_match_sql(point)

    with sqlite3.connect(db_file) as conn:
        cur = conn.cursor()

        cur.execute(
            f"""
            SELECT odds
            FROM line_snapshots
            WHERE event_id = ?
              AND market = ?
              AND outcome_name = ?
              AND {point_sql}
            ORDER BY snapshot_time DESC
            LIMIT 1
            """,
            (event_id, market, outcome_name, *point_params),
        )
        prev_row = cur.fetchone()

        cur.execute(
            f"""
            SELECT odds
            FROM line_snapshots
            WHERE event_id = ?
              AND market = ?
              AND outcome_name = ?
              AND {point_sql}
            ORDER BY snapshot_time ASC
            LIMIT 1
            """,
            (event_id, market, outcome_name, *point_params),
        )
        open_row = cur.fetchone()

    prev_odds = prev_row[0] if prev_row else None
    open_odds = open_row[0] if open_row else None
    return prev_odds, open_odds


def insert_line_snapshots(db_file: str, scan_id: str, rows: List[dict]) -> List[dict]:
    if not rows:
        return []

    enriched_rows: List[dict] = []

    with sqlite3.connect(db_file) as conn:
        cur = conn.cursor()

        for row in rows:
            prev_odds, open_odds = get_previous_and_open_odds(
                db_file,
                row["event_id"],
                row["market"],
                row["outcome_name"],
                row["point"],
            )

            snapshot_id = str(uuid.uuid4())
            move_from_prev = row["odds"] - prev_odds if prev_odds is not None else None
            move_from_open = row["odds"] - open_odds if open_odds is not None else None

            db_row = {
                "id": snapshot_id,
                "scan_id": scan_id,
                **row,
                "prev_odds": prev_odds,
                "open_odds": open_odds,
                "move_from_prev": move_from_prev,
                "move_from_open": move_from_open,
            }

            cur.execute("""
                INSERT INTO line_snapshots (
                    id, scan_id, snapshot_time, sport, event_id, commence_time,
                    home_team, away_team, market, outcome_name, point, bookmaker,
                    odds, implied_prob, consensus_prob, edge_pct, signal_tier,
                    prev_odds, open_odds, move_from_prev, move_from_open
                )
                VALUES (
                    :id, :scan_id, :snapshot_time, :sport, :event_id, :commence_time,
                    :home_team, :away_team, :market, :outcome_name, :point, :bookmaker,
                    :odds, :implied_prob, :consensus_prob, :edge_pct, :signal_tier,
                    :prev_odds, :open_odds, :move_from_prev, :move_from_open
                )
            """, db_row)

            enriched_rows.append(db_row)

        conn.commit()

    return enriched_rows


def insert_signals(db_file: str, scan_id: str, signal_rows: List[dict]) -> int:
    if not signal_rows:
        return 0

    with sqlite3.connect(db_file) as conn:
        cur = conn.cursor()

        for row in signal_rows:
            cur.execute("""
                INSERT INTO signals (
                    signal_id, scan_id, snapshot_id, snapshot_time, sport, event_id, commence_time,
                    game, market, selection, point, bookmaker, odds, implied_prob, consensus_prob,
                    edge_pct, signal_tier, signal_rank, prev_odds, open_odds, move_from_prev,
                    move_from_open, clv_odds, clv_edge_pct, result, pnl_units, notes
                )
                VALUES (
                    :signal_id, :scan_id, :snapshot_id, :snapshot_time, :sport, :event_id, :commence_time,
                    :game, :market, :selection, :point, :bookmaker, :odds, :implied_prob, :consensus_prob,
                    :edge_pct, :signal_tier, :signal_rank, :prev_odds, :open_odds, :move_from_prev,
                    :move_from_open, :clv_odds, :clv_edge_pct, :result, :pnl_units, :notes
                )
            """, row)

        conn.commit()

    return len(signal_rows)


def insert_scan_log(
    db_file: str,
    scan_id: str,
    run_time: str,
    sports_scanned: str,
    total_games: int,
    total_best_line_rows: int,
    total_signal_rows: int,
) -> None:
    with sqlite3.connect(db_file) as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO scans (
                scan_id, run_time, sports_scanned, total_games,
                total_best_line_rows, total_signal_rows
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            scan_id,
            run_time,
            sports_scanned,
            total_games,
            total_best_line_rows,
            total_signal_rows,
        ))
        conn.commit()


def get_signal_report_df(db_file: str, scan_id: str, max_rows: int) -> pd.DataFrame:
    with sqlite3.connect(db_file) as conn:
        query = """
            SELECT
                sport AS Sport,
                game AS Game,
                market AS Market,
                selection AS Selection,
                point AS Point,
                odds AS Odds,
                ROUND(implied_prob * 100, 2) AS "Implied %",
                ROUND(consensus_prob * 100, 2) AS "Fair %",
                ROUND(edge_pct, 2) AS "Edge %",
                bookmaker AS Book,
                commence_time AS "Start Time",
                snapshot_time AS "Snapshot Time",
                signal_tier AS Tier,
                signal_rank AS Rank,
                prev_odds AS "Prev Odds",
                open_odds AS "Open Odds",
                move_from_prev AS "Move From Prev",
                move_from_open AS "Move From Open",
                clv_odds AS "CLV Odds",
                ROUND(clv_edge_pct, 2) AS "CLV Edge %",
                result AS Result,
                pnl_units AS "PnL Units",
                notes AS Notes
            FROM signals
            WHERE scan_id = ?
            ORDER BY signal_rank ASC
            LIMIT ?
        """
        return pd.read_sql_query(query, conn, params=(scan_id, max_rows))


def get_diagnostics_df(db_file: str, scan_id: str) -> pd.DataFrame:
    with sqlite3.connect(db_file) as conn:
        query = """
            SELECT
                sport AS Sport,
                away_team || ' @ ' || home_team AS Game,
                market AS Market,
                outcome_name AS Selection,
                point AS Point,
                odds AS Odds,
                ROUND(implied_prob * 100, 2) AS "Implied %",
                ROUND(consensus_prob * 100, 2) AS "Fair %",
                ROUND(edge_pct, 2) AS "Edge %",
                bookmaker AS Book,
                signal_tier AS Tier,
                prev_odds AS "Prev Odds",
                open_odds AS "Open Odds",
                move_from_prev AS "Move From Prev",
                move_from_open AS "Move From Open",
                commence_time AS "Start Time",
                snapshot_time AS "Snapshot Time"
            FROM line_snapshots
            WHERE scan_id = ?
            ORDER BY edge_pct DESC
        """
        return pd.read_sql_query(query, conn, params=(scan_id,))
