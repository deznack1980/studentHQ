"""
SportsModel daily pipeline runner.

Runs the full pipeline in order, logs all output to logs/daily_run_YYYY-MM-DD.log,
then generates the daily report and sends email alerts.

Usage:
    python daily_run.py               # full run (skips main.py odds fetch)
    python daily_run.py --fetch-odds  # fetch fresh odds first (uses API quota)
    python daily_run.py --report-only # skip pipeline, regenerate report + alert only
"""
import argparse
import logging
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
LOG_DIR    = SCRIPT_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

TODAY = date.today().isoformat()
LOG_FILE = LOG_DIR / f"daily_run_{TODAY}.log"

# ── Logging: file + console ───────────────────────────────────────────────────
fmt = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%H:%M:%S")
root = logging.getLogger()
root.setLevel(logging.DEBUG)

fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
fh.setLevel(logging.DEBUG)
fh.setFormatter(fmt)
root.addHandler(fh)

ch = logging.StreamHandler(sys.stdout)
ch.setLevel(logging.INFO)
ch.setFormatter(fmt)
root.addHandler(ch)

log = logging.getLogger("daily_run")

# ── Pipeline definition ───────────────────────────────────────────────────────
# Each entry: (label, script, stop_on_failure)
PIPELINE = [
    ("Settle tracked picks",    "settle_predictions.py",       False),
    ("Build MLB features",     "build_mlb_features.py",     True),
    ("Generate picks",         "mlb_pick_engine.py",         True),
    ("Backtest",               "backtest_mlb.py",            True),
    ("Profitability test",     "profitability_test.py",      True),
    ("Edge analysis",          "edge_analysis.py",           False),
    ("Walk-forward validate",  "walk_forward_validation.py", False),
    ("Generate daily report",  "generate_daily_report.py",   False),
]

ODDS_FETCH_STEP = ("Fetch live odds",  "main.py",  False)


def run_script(label: str, script: str) -> bool:
    log.info("START  %s  (%s)", label, script)
    path = SCRIPT_DIR / script
    if not path.exists():
        log.warning("SKIP   %s — file not found: %s", label, path)
        return True

    result = subprocess.run(
        [sys.executable, str(path)],
        capture_output=True,
        text=True,
        cwd=str(SCRIPT_DIR),
        env=None,       # inherit the calling process's env (includes ODDS_API_KEY)
    )

    for line in result.stdout.splitlines():
        log.debug("  [stdout] %s", line)
    for line in result.stderr.splitlines():
        log.debug("  [stderr] %s", line)

    if result.returncode == 0:
        log.info("OK     %s", label)
        return True
    else:
        log.error("FAIL   %s  (exit=%d)", label, result.returncode)
        # Last 10 stderr lines to console for visibility
        tail = result.stderr.strip().splitlines()[-10:]
        for line in tail:
            log.error("       %s", line)
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch-odds",  action="store_true",
                        help="Run main.py first to fetch fresh odds from The Odds API")
    parser.add_argument("--report-only", action="store_true",
                        help="Skip pipeline; regenerate report and send alert only")
    args = parser.parse_args()

    log.info("=" * 60)
    log.info("SportsModel daily run  [%s]", datetime.now().strftime("%Y-%m-%d %H:%M"))
    log.info("=" * 60)

    results = {}

    if args.report_only:
        log.info("--report-only: skipping pipeline")
        pipeline = [
            ("Generate daily report", "generate_daily_report.py", False),
            ("Email alert",           "email_alert.py",           False),
        ]
    else:
        pipeline = list(PIPELINE)
        if args.fetch_odds:
            log.info("--fetch-odds: prepending live odds fetch")
            pipeline.insert(0, ODDS_FETCH_STEP)
        pipeline.append(("Email alert", "email_alert.py", False))

    failed = False
    for label, script, stop_on_fail in pipeline:
        ok = run_script(label, script)
        results[label] = "OK" if ok else "FAIL"
        if not ok and stop_on_fail:
            log.error("Pipeline halted after critical failure in: %s", label)
            failed = True
            break

    # ── Summary ────────────────────────────────────────────────────────────────
    log.info("")
    log.info("RUN SUMMARY")
    log.info("-" * 40)
    for label, status in results.items():
        log.info("  %-32s  %s", label, status)

    fail_count = sum(1 for s in results.values() if s == "FAIL")
    if fail_count == 0:
        log.info("All steps completed successfully.")
    else:
        log.warning("%d step(s) failed. See %s for details.", fail_count, LOG_FILE)

    log.info("Log written to: %s", LOG_FILE)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
