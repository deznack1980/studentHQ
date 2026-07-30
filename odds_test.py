import os
import time
import uuid
import yaml
import sqlite3
import logging
import hashlib
import requests
import pandas as pd
from datetime import datetime, timezone
from typing import List, Dict, Optional, Tuple

# ========================
# HELPERS
# ========================

def load_config(config_file: str = "config.yaml") -> dict:
    with open(config_file, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None

def is_future_event(commence_time: Optional[str], min_minutes_ahead: int = 5) -> bool:
    event_dt = parse_iso_datetime(commence_time)
    if event_dt is None:
        return False
    now_dt = datetime.now(timezone.utc)
    return (event_dt - now_dt).total_seconds() > (min_minutes_ahead * 60)

def american_to_prob(odds: Optional[int]) -> Optional[float]:
    if odds is None:
        return None
    if odds > 0:
        return 100 / (odds + 100)
    return abs(odds) / (abs(odds) + 100)

def remove_vig_two_way(prob_a: float, prob_b: float) -> Tuple[float, float]:
    total = prob_a + prob_b
    if total == 0:
        return prob_a, prob_b
    return prob_a / total, prob_b / total

def calculate_edge(consensus_prob: Optional[float], implied_prob: Optional[float]) -> Optional[float]:
    if consensus_prob is None or implied_prob is None:
        return None
    return (consensus_prob - implied_prob) * 100

def normalize_point(point) -> Optional[float]:
    if point is None:
        return None
    try:
        return float(point)
    except (TypeError, ValueError):
        return None

def build_event_id(sport: str, home_team: str, away_team: str, commence_time: str) -> str:
    raw = f"{sport}::{away_team}::{home_team}::{commence_time}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()

# ========================
# CONFIG + LOGGING
# ========================

CONFIG = load_config()

API_KEY = os.environ.get("ODDS_API_KEY")
if not API_KEY:
    raise ValueError("ODDS_API_KEY environment variable not set.")

SPORTS = CONFIG.get("sports", [
    "baseball_mlb",
    "basketball_nba",
    "basketball_wnba",
    "icehockey_nhl"
])

REGION = CONFIG.get("region", "us")
MARKETS = CONFIG.get("markets", "h2h,spreads,totals")
ODDS_FORMAT = CONFIG.get("odds_format", "american")

WATCH_THRESHOLD = float(CONFIG.get("watch_threshold", 2.5))
BET_THRESHOLD = float(CONFIG.get("bet_threshold", 4.5))

MIN_ODDS = int(CONFIG.get("min_odds", -300))
MAX_ODDS = int(CONFIG.get("max_odds", 500))

API_CALL_DELAY = float(CONFIG.get("api_call_delay", 1))
MIN_MINUTES_AHEAD = int(CONFIG.get("min_minutes_ahead", 5))
MAX_RETRIES = int(CONFIG.get("max_retries", 2))
REQUEST_TIMEOUT = int(CONFIG.get("request_timeout", 30))

KEEP_ONE_SIDE_PER_MARKET = bool(CONFIG.get("keep_one_side_per_market", True))

OUTPUT_FILE = CONFIG.get("output_file", "value_bets.xlsx")
DB_FILE = CONFIG.get("db_file", "sports_intelligence.db")
LOG_FILE = CONFIG.get("log_file", "sports_engine.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)

# ========================
# DATABASE
# ========================

def init_db() -> None:
    with sqlite3.connect(DB_FILE) as conn:
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS odds_snapshots (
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
                signal_tier TEXT
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS scan_runs (
                scan_id TEXT PRIMARY KEY,
                run_time TEXT NOT NULL,
                sports_scanned TEXT,
                total_games INTEGER,
                total_snapshot_rows INTEGER,
                total_report_rows INTEGER
            )
        """)

        conn.commit()

def insert_snapshot_rows(rows: List[dict]) -> int:
    if not rows:
        return 0

    with sqlite3.connect(DB_FILE) as conn:
        cur = conn.cursor()
        cur.executemany("""
            INSERT INTO odds_snapshots (
                id, scan_id, snapshot_time, sport, event_id, commence_time,
                home_team, away_team, market, outcome_name, point,
                bookmaker, odds, implied_prob, consensus_prob, edge_pct, signal_tier
            )
            VALUES (
                :id, :scan_id, :snapshot_time, :sport, :event_id, :commence_time,
                :home_team, :away_team, :market, :outcome_name, :point,
                :bookmaker, :odds, :implied_prob, :consensus_prob, :edge_pct, :signal_tier
            )
        """, rows)
        conn.commit()

    return len(rows)

def log_scan_run(scan_id: str, total_games: int, total_snapshot_rows: int, total_report_rows: int) -> None:
    with sqlite3.connect(DB_FILE) as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO scan_runs (
                scan_id, run_time, sports_scanned, total_games,
                total_snapshot_rows, total_report_rows
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            scan_id,
            utc_now_iso(),
            ",".join(SPORTS),
            total_games,
            total_snapshot_rows,
            total_report_rows
        ))
        conn.commit()

# ========================
# SIGNAL RULES
# ========================

def odds_in_allowed_range(odds: Optional[int]) -> bool:
    if odds is None:
        return False
    return MIN_ODDS <= odds <= MAX_ODDS

def classify_signal(edge_pct: Optional[float]) -> str:
    if edge_pct is None:
        return "NONE"
    if edge_pct >= BET_THRESHOLD:
        return "BET"
    if edge_pct >= WATCH_THRESHOLD:
        return "WATCH"
    return "NONE"

# ========================
# API
# ========================

def fetch_odds(sport: str) -> list:
    url = f"https://api.the-odds-api.com/v4/sports/{sport}/odds/"
    params = {
        "apiKey": API_KEY,
        "regions": REGION,
        "markets": MARKETS,
        "oddsFormat": ODDS_FORMAT,
    }

    for attempt in range(MAX_RETRIES + 1):
        try:
            response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            logging.info(f"{sport} | status={response.status_code}")
            return response.json()

        except requests.exceptions.HTTPError as e:
            status = e.response.status_code if e.response is not None else None
            if status in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES:
                backoff = 2 ** attempt
                logging.warning(f"{sport} | HTTP {status}, retrying in {backoff}s...")
                time.sleep(backoff)
                continue
            logging.error(f"{sport} | request failed: {e}")
            return []

        except requests.exceptions.RequestException as e:
            if attempt < MAX_RETRIES:
                backoff = 2 ** attempt
                logging.warning(f"{sport} | request error, retrying in {backoff}s... {e}")
                time.sleep(backoff)
                continue
            logging.error(f"{sport} | request failed: {e}")
            return []

        except Exception as e:
            logging.exception(f"{sport} | unexpected error: {e}")
            return []

        finally:
            time.sleep(API_CALL_DELAY)

    return []

# ========================
# CONSENSUS
# ========================

def build_market_consensus(bookmakers: List[dict], market_key: str) -> Dict[str, float]:
    grouped: Dict[str, List[float]] = {}

    for bookmaker in bookmakers:
        for market in bookmaker.get("markets", []):
            if market.get("key") != market_key:
                continue

            outcomes = market.get("outcomes", [])
            if len(outcomes) != 2:
                continue

            o1, o2 = outcomes[0], outcomes[1]
            price1 = o1.get("price")
            price2 = o2.get("price")

            if not odds_in_allowed_range(price1) or not odds_in_allowed_range(price2):
                continue

            p1 = american_to_prob(price1)
            p2 = american_to_prob(price2)
            if p1 is None or p2 is None:
                continue

            nv1, nv2 = remove_vig_two_way(p1, p2)

            if market_key == "h2h":
                k1 = str(o1.get("name"))
                k2 = str(o2.get("name"))
            else:
                pt1 = normalize_point(o1.get("point"))
                pt2 = normalize_point(o2.get("point"))
                k1 = f"{o1.get('name')}|{pt1}"
                k2 = f"{o2.get('name')}|{pt2}"

            grouped.setdefault(k1, []).append(nv1)
            grouped.setdefault(k2, []).append(nv2)

    consensus: Dict[str, float] = {}
    for key, values in grouped.items():
        if values:
            consensus[key] = round(sum(values) / len(values), 6)

    return consensus

# ========================
# ROW PROCESSING
# ========================

def dedupe_best_lines(rows: List[dict]) -> List[dict]:
    """
    Keep best bookmaker price for the same exact side/outcome.
    Grouping is outcome-specific, so max(odds) is appropriate for American odds.
    """
    grouped: Dict[str, List[dict]] = {}

    for row in rows:
        key = "|".join([
            row["event_id"],
            row["market"],
            row["outcome_name"],
            str(row["point"])
        ])
        grouped.setdefault(key, []).append(row)

    best_rows: List[dict] = []
    for group_rows in grouped.values():
        best_row = max(group_rows, key=lambda r: r["odds"])
        best_rows.append(best_row)

    return best_rows

def keep_best_one_side_per_market(rows: List[dict]) -> List[dict]:
    """
    Keep only the strongest side for each event/market/point.
    Prevents contradictory final output.
    """
    grouped: Dict[str, List[dict]] = {}

    for row in rows:
        point_key = "NA" if row["point"] is None else str(row["point"])
        key = "|".join([row["event_id"], row["market"], point_key])
        grouped.setdefault(key, []).append(row)

    final_rows: List[dict] = []
    for group_rows in grouped.values():
        best_row = max(group_rows, key=lambda r: r["edge_pct"] if r["edge_pct"] is not None else -9999)
        final_rows.append(best_row)

    return final_rows

def make_snapshot_rows_for_game(game: dict, sport: str, scan_id: str) -> List[dict]:
    home_team = game.get("home_team")
    away_team = game.get("away_team")
    commence_time = game.get("commence_time")
    bookmakers = game.get("bookmakers", [])

    if not is_future_event(commence_time, MIN_MINUTES_AHEAD):
        return []

    event_id = build_event_id(sport, home_team, away_team, commence_time)
    snapshot_time = utc_now_iso()

    all_rows: List[dict] = []

    for market_key in ["h2h", "spreads", "totals"]:
        consensus_probs = build_market_consensus(bookmakers, market_key)
        raw_rows: List[dict] = []

        for bookmaker in bookmakers:
            bookmaker_title = bookmaker.get("title", "Unknown")

            for market in bookmaker.get("markets", []):
                if market.get("key") != market_key:
                    continue

                for outcome in market.get("outcomes", []):
                    odds = outcome.get("price")
                    if not odds_in_allowed_range(odds):
                        continue

                    point = normalize_point(outcome.get("point"))
                    name = str(outcome.get("name"))
                    implied_prob = american_to_prob(odds)

                    if market_key == "h2h":
                        consensus_key = name
                    else:
                        consensus_key = f"{name}|{point}"

                    consensus_prob = consensus_probs.get(consensus_key)
                    if implied_prob is None or consensus_prob is None:
                        continue

                    edge_pct = calculate_edge(consensus_prob, implied_prob)
                    signal_tier = classify_signal(edge_pct)

                    raw_rows.append({
                        "id": str(uuid.uuid4()),
                        "scan_id": scan_id,
                        "snapshot_time": snapshot_time,
                        "sport": sport,
                        "event_id": event_id,
                        "commence_time": commence_time,
                        "home_team": home_team,
                        "away_team": away_team,
                        "market": market_key,
                        "outcome_name": name,
                        "point": point,
                        "bookmaker": bookmaker_title,
                        "odds": odds,
                        "implied_prob": round(implied_prob, 6),
                        "consensus_prob": round(consensus_prob, 6),
                        "edge_pct": round(edge_pct, 2),
                        "signal_tier": signal_tier
                    })

        best_line_rows = dedupe_best_lines(raw_rows)
        all_rows.extend(best_line_rows)

    return all_rows

# ========================
# SCAN
# ========================

def scan_all_sports(scan_id: str) -> Tuple[List[dict], int]:
    all_rows: List[dict] = []
    total_games = 0

    for sport in SPORTS:
        logging.info(f"Scanning {sport}...")
        games = fetch_odds(sport)

        if not games:
            continue

        total_games += len(games)

        for game in games:
            game_rows = make_snapshot_rows_for_game(game, sport, scan_id)
            all_rows.extend(game_rows)

    if KEEP_ONE_SIDE_PER_MARKET:
        all_rows = keep_best_one_side_per_market(all_rows)

    return all_rows, total_games

# ========================
# REPORTING
# ========================

def get_current_report(scan_id: str) -> pd.DataFrame:
    with sqlite3.connect(DB_FILE) as conn:
        query = """
            SELECT
                sport AS Sport,
                away_team || ' @ ' || home_team AS Game,
                market AS Market,
                outcome_name AS Selection,
                point AS Point,
                odds AS Odds,
                ROUND(implied_prob * 100, 2) AS "Implied %",
                ROUND(consensus_prob * 100, 2) AS "Model %",
                ROUND(edge_pct, 2) AS "Edge %",
                bookmaker AS Book,
                commence_time AS "Start Time",
                snapshot_time AS "Snapshot Time",
                signal_tier AS Tier
            FROM odds_snapshots
            WHERE scan_id = ?
            AND edge_pct > 0
            ORDER BY
                CASE
                    WHEN edge_pct IS NULL THEN -9999
                    ELSE edge_pct
                END DESC
        """
        df = pd.read_sql_query(query, conn, params=(scan_id,))
    return df
def save_report(df: pd.DataFrame) -> None:
    print("DEBUG - rows received by save_report:", len(df))
    print("DEBUG - columns:", list(df.columns))

    export_df = df.copy()

    if not export_df.empty:
        print("DEBUG - first few Edge % values:", export_df["Edge %"].head(10).tolist())

    if export_df.empty:
        export_df = pd.DataFrame(columns=[
            "Sport",
            "Game",
            "Market",
            "Selection",
            "Point",
            "Odds",
            "Implied %",
            "Model %",
            "Edge %",
            "Book",
            "Start Time",
            "Snapshot Time",
            "Tier"
        ])
        logging.info("No WATCH or BET signals found. Writing empty report.")

    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
        export_df.to_excel(writer, sheet_name="signals", index=False)
        ws = writer.sheets["signals"]

        for col in ws.columns:
            max_len = 0
            col_letter = col[0].column_letter
            for cell in col:
                val = "" if cell.value is None else str(cell.value)
                max_len = max(max_len, len(val))
            ws.column_dimensions[col_letter].width = min(max_len + 2, 28)

        ws.freeze_panes = "A2"

    logging.info(f"Saved {len(export_df)} rows to {OUTPUT_FILE}")


    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
        export_df.to_excel(writer, sheet_name="signals", index=False)
        ws = writer.sheets["signals"]


        # ===== HARD FILTER =====

        # ===== RANKING =====
        export_df = export_df.sort_values(by="Edge %", ascending=False)
        export_df = export_df.drop_duplicates(subset=["Game", "Market"], keep="first")
        export_df = export_df.head(5)
        export_df.to_excel(writer, sheet_name="signals", index=False)
        ws = writer.sheets["signals"]

        for col in ws.columns:
            max_len = 0
            col_letter = col[0].column_letter
            for cell in col:
                val = "" if cell.value is None else str(cell.value)
                max_len = max(max_len, len(val))
            ws.column_dimensions[col_letter].width = min(max_len + 2, 28)

        ws.freeze_panes = "A2"

    logging.info(f"Saved {len(export_df)} rows to {OUTPUT_FILE}")

# ========================
# MAIN
# ========================

def main() -> None:
    init_db()

    scan_id = str(uuid.uuid4())

    rows, total_games = scan_all_sports(scan_id)
    total_snapshot_rows = insert_snapshot_rows(rows)

    df = get_current_report(scan_id)
    save_report(df)

    total_report_rows = len(df)
    log_scan_run(scan_id, total_games, total_snapshot_rows, total_report_rows)

    logging.info(
        f"Done | games={total_games} | snapshot_rows={total_snapshot_rows} | report_rows={total_report_rows}"
    )

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        logging.critical(f"Fatal error: {e}", exc_info=True)