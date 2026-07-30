"""
SportsModel email and SMS alert sender.

Setup (do once):
  1. Gmail: Settings -> Security -> "App Passwords" (requires 2FA enabled)
     Generate a 16-character app password for "Mail / Windows Computer"
  2. Fill in ALERT_CONFIG below, OR set environment variables:
       SPORTSMODEL_SMTP_USER  = your Gmail address
       SPORTSMODEL_SMTP_PASS  = your 16-char app password
       SPORTSMODEL_RECIPIENTS = comma-separated email addresses
       SPORTSMODEL_SMS_GATE   = comma-separated SMS gateway addresses (optional)

SMS gateway addresses (use your 10-digit number + carrier domain):
  AT&T:        3125550100@txt.att.net
  Verizon:     3125550100@vtext.com
  T-Mobile:    3125550100@tmomail.net
  Sprint:      3125550100@messaging.sprintpcs.com
  US Cellular: 3125550100@email.uscc.net
  Cricket:     3125550100@sms.cricketwireless.net
  Boost:       3125550100@sms.myboostmobile.com
  Metro PCS:   3125550100@mymetropcs.com
"""
import os
import smtplib
import sys
from datetime import date, datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import pandas as pd

# ── Config (override with env vars) ──────────────────────────────────────────
ALERT_CONFIG = {
    "smtp_host":   "smtp.gmail.com",
    "smtp_port":   587,
    "smtp_user":   os.getenv("SPORTSMODEL_SMTP_USER", "YOUR_GMAIL@gmail.com"),
    "smtp_pass":   os.getenv("SPORTSMODEL_SMTP_PASS", "YOUR_APP_PASSWORD"),
    "recipients":  os.getenv("SPORTSMODEL_RECIPIENTS", "deznack@gmail.com").split(","),
    "sms_gates":   [g for g in os.getenv("SPORTSMODEL_SMS_GATE", "").split(",") if g],
}

DAILY_REPORT   = "daily_report.csv"
ALERT_DIR      = Path("alerts")
VALIDATION_CSV = "walk_forward_summary.csv"
TODAY          = date.today().isoformat()
MAX_TOP_PICKS  = 10

VALIDATION_WARNING = (
    "VALIDATION WARNING: Walk-forward validation is currently NEGATIVE in both test windows.\n"
    "All picks are tagged PAPER ONLY. DO NOT place real bets until validation improves."
)


# ── Helpers ───────────────────────────────────────────────────────────────────
def check_validation_passes() -> bool:
    try:
        df = pd.read_csv(VALIDATION_CSV)
        df["roi_float"] = (
            df["ROI"].str.rstrip("%").str.replace("+", "", regex=False).astype(float)
        )
        from collections import defaultdict
        by_filter: dict = defaultdict(list)
        for _, row in df.iterrows():
            by_filter[row["Filter"]].append(row["roi_float"])
        return any(len(v) == 2 and all(r > 0 for r in v) for v in by_filter.values())
    except Exception:
        return False


def load_report() -> pd.DataFrame:
    if not Path(DAILY_REPORT).exists():
        return pd.DataFrame()
    return pd.read_csv(DAILY_REPORT)


def format_odds(odds: float) -> str:
    o = int(odds)
    return f"+{o}" if o > 0 else str(o)


def build_email_body(df: pd.DataFrame, validation_passes: bool) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"SportsModel Daily Alert  --  {now}",
        "=" * 60,
    ]

    if not validation_passes:
        lines += ["", "*** " + VALIDATION_WARNING, ""]

    # Top picks by edge
    top = df.sort_values("Edge", ascending=False).head(MAX_TOP_PICKS)
    lines += [f"TOP {len(top)} PICKS BY EDGE", "-" * 60]
    for i, (_, r) in enumerate(top.iterrows(), 1):
        edge_pct = f"{float(r['Edge']):.1%}"
        mp       = f"{float(r['Model Probability']):.1%}"
        mkp      = f"{float(r['Market Probability']):.1%}"
        agree    = "AGREE" if str(r.get("Market Agreement", "")).lower() in ("true", "1") else "DISAGREE"
        rec      = str(r.get("Recommendation", ""))
        lines.append(
            f"  {i:>2}. {str(r['Game']):<38}  PICK: {str(r['Pick']):<5}"
            f"  {format_odds(float(r['Pick Odds'])):>6}  Edge: {edge_pct:>6}"
            f"  Model: {mp}  Mkt: {mkp}  [{agree}]"
        )
        lines.append(f"      -> {rec}")

    # Market disagreement section
    disagree = df[df["Market Agreement"].astype(str).str.lower().isin(["false", "0"])]
    if not disagree.empty:
        lines += ["", f"MARKET DISAGREEMENT BETS  ({len(disagree)} picks)", "-" * 60]
        for _, r in disagree.sort_values("Edge", ascending=False).iterrows():
            edge_pct = f"{float(r['Edge']):.1%}"
            lines.append(
                f"  {str(r['Game']):<38}  PICK: {str(r['Pick']):<5}"
                f"  {format_odds(float(r['Pick Odds'])):>6}  Edge: {edge_pct}"
            )
            lines.append(f"    -> {str(r.get('Recommendation',''))}")

    # Summary stats
    high  = df[df["Edge"].astype(float) >= 0.24]
    strong = df[(df["Edge"].astype(float) >= 0.20) & (df["Edge"].astype(float) < 0.24)]
    watch  = df[(df["Edge"].astype(float) >= 0.15) & (df["Edge"].astype(float) < 0.20)]

    lines += [
        "",
        "SUMMARY",
        "-" * 60,
        f"  Total picks:        {len(df)}",
        f"  HIGH EDGE (24%+):   {len(high)}",
        f"  STRONG (20-24%):    {len(strong)}",
        f"  WATCHLIST (15-20%): {len(watch)}",
        f"  Market disagree:    {len(disagree)}",
        "",
        f"Report file: {Path(DAILY_REPORT).resolve()}",
        "",
        "Validation status: " + ("PASS" if validation_passes else "FAIL — PAPER ONLY"),
        "",
        "--- SportsModel | Automated Alert ---",
    ]

    return "\n".join(lines)


def build_sms_body(df: pd.DataFrame, validation_passes: bool) -> str:
    """Compact body for SMS (keep under 160 chars per logical message)."""
    top3 = df.sort_values("Edge", ascending=False).head(3)
    parts = [f"SportsModel {TODAY}"]
    if not validation_passes:
        parts.append("PAPER ONLY")
    for _, r in top3.iterrows():
        edge_pct = f"{float(r['Edge']):.0%}"
        parts.append(f"{r['Pick']} {format_odds(float(r['Pick Odds']))} edge={edge_pct}")
    return " | ".join(parts)


def save_alert_copy(body: str):
    ALERT_DIR.mkdir(exist_ok=True)
    ts   = datetime.now().strftime("%Y-%m-%d_%H%M")
    path = ALERT_DIR / f"alert_{ts}.txt"
    path.write_text(body, encoding="utf-8", errors="replace")
    return path


def send_email(subject: str, body: str, recipients: list[str]) -> bool:
    cfg = ALERT_CONFIG
    if "YOUR_GMAIL" in cfg["smtp_user"] or "YOUR_APP" in cfg["smtp_pass"]:
        print("  [SKIP] Email not configured — set SPORTSMODEL_SMTP_USER / SPORTSMODEL_SMTP_PASS")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = cfg["smtp_user"]
    msg["To"]      = ", ".join(recipients)
    msg.attach(MIMEText(body, "plain"))

    try:
        with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.login(cfg["smtp_user"], cfg["smtp_pass"])
            server.sendmail(cfg["smtp_user"], recipients, msg.as_string())
        print(f"  [OK] Email sent to: {', '.join(recipients)}")
        return True
    except Exception as e:
        print(f"  [ERROR] Email failed: {e}")
        return False


def send_sms(body: str, gates: list[str]) -> bool:
    if not gates:
        return True
    return send_email(f"SportsModel {TODAY}", body, gates)


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print(f"\n  SportsModel email alert  [{datetime.now().strftime('%Y-%m-%d %H:%M')}]")

    df = load_report()
    if df.empty:
        print("  [ERROR] daily_report.csv is empty or missing — run generate_daily_report.py first")
        sys.exit(1)

    validation_passes = check_validation_passes()
    status_tag        = "LIVE" if validation_passes else "PAPER ONLY"
    subject           = f"SportsModel {TODAY} [{status_tag}] — {len(df)} picks"

    email_body = build_email_body(df, validation_passes)
    sms_body   = build_sms_body(df, validation_passes)

    # Archive a copy regardless of whether email is configured
    alert_path = save_alert_copy(email_body)
    print(f"  Alert archived: {alert_path}")

    cfg = ALERT_CONFIG
    send_email(subject, email_body, cfg["recipients"])
    if cfg["sms_gates"]:
        send_sms(sms_body, cfg["sms_gates"])
        print(f"  SMS sent to {len(cfg['sms_gates'])} gateway(s)")


if __name__ == "__main__":
    main()
