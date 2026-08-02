# SportsModel

A scheduled, validation-first MLB betting intelligence system. The system fetches live odds, applies an independent statistical model, calculates edge versus the market, and generates daily picks for paper tracking.

> **STATUS: NOT APPROVED FOR LIVE BETTING**
> Walk-forward validation is currently negative in both test windows. All picks are tagged PAPER ONLY. See [Validation Status](#walk-forward-validation-status) below.

---

## Architecture

```
The Odds API
     |
     v
main.py  ──────────────────────────────>  sports_intelligence.db
                                                   |
build_mlb_features.py  <───────────────────────────┘
     |
     v
mlb_features.csv
     |
     v
mlb_pick_engine.py  ──────────────────>  mlb_picks.csv
     |
     v
backtest_mlb.py  ─────────────────────>  mlb_backtest_results.csv
     |
     v
profitability_test.py  ───────────────>  mlb_profitability_results.csv
     |
     v
edge_analysis.py  ────────────────────>  edge_analysis.csv
     |
     v
walk_forward_validation.py  ──────────>  walk_forward_results.csv
                                          walk_forward_summary.csv
     |
     v
generate_daily_report.py  ────────────>  daily_report.csv
                                          daily_reports/daily_report_YYYY-MM-DD.csv
     |
     v
email_alert.py  ──────────────────────>  Email + SMS alerts
                                          alerts/alert_YYYY-MM-DD_HHMM.txt
```

---

## Data Pipeline

| Script | Input | Output | Purpose |
|---|---|---|---|
| `main.py` | Odds API | `sports_intelligence.db` | Fetch live odds for all configured sports |
| `build_mlb_features.py` | `sports_intelligence.db` | `mlb_features.csv` | Extract historical MLB game data |
| `mlb_pick_engine.py` | `mlb_features.csv` | `mlb_picks.csv` | Generate picks using the edge framework |
| `backtest_mlb.py` | `mlb_picks.csv`, `mlb_features.csv` | `mlb_backtest_results.csv` | Join picks with actual outcomes |
| `profitability_test.py` | `mlb_backtest_results.csv` | `mlb_profitability_results.csv` | Calculate profit/ROI per pick |
| `edge_analysis.py` | `mlb_picks.csv`, `mlb_profitability_results.csv` | `edge_analysis.csv` | Full edge-segmented ROI analysis |
| `walk_forward_validation.py` | `mlb_features.csv` | `walk_forward_results.csv` | Out-of-sample validation |
| `generate_daily_report.py` | `sports_intelligence.db`, `mlb_features.csv` | `daily_report.csv` | Today's picks with recommendations |
| `email_alert.py` | `daily_report.csv` | Email + SMS | Send alerts |
| `daily_run.py` | — | Logs, reports, alerts | Orchestrates the full pipeline |

---

## Model Formula

The model is intentionally simple and uses only two team-level statistics.

### Step 1 — Raw Score

```
raw_score = (home_win_pct - away_win_pct) * 50
          + (home_run_diff - away_run_diff) * 10
          + HOME_FIELD_ADVANTAGE (3.0)
```

- `win_pct` and `run_diff` are season-to-date averages from completed games.
- `HOME_FIELD_ADVANTAGE = 3.0` is a constant added to every game.
- No pitcher, bullpen, weather, or injury data is currently used.

### Step 2 — Model Probability

```
model_home_prob = 1 / (1 + exp(-raw_score / SCORE_SCALE))
model_away_prob = 1 - model_home_prob
```

`SCORE_SCALE = 15.0` controls the sigmoid steepness. A raw_score of 15 maps to ~73% probability.

### Step 3 — Market Probability (vig removed)

```
home_raw_imp = abs(home_ml) / (abs(home_ml) + 100)   # if negative
             = 100 / (home_ml + 100)                  # if positive

market_home_prob = home_raw_imp / (home_raw_imp + away_raw_imp)
market_away_prob = away_raw_imp / (home_raw_imp + away_raw_imp)
```

Dividing by the sum removes the book's vig (typically 4–5%).

### Step 4 — Edge

```
home_edge = model_home_prob - market_home_prob
away_edge = model_away_prob - market_away_prob   (always = -home_edge)
```

### Step 5 — Pick Selection

The side with the higher edge is selected. If `home_edge >= away_edge`, pick home.

---

## Edge Framework

The edge framework cleanly separates the model's view from the market's view:

| Signal | Meaning |
|---|---|
| `selected_edge > 0` | Model thinks this team is more likely to win than the market implies |
| `selected_edge >= 0.15` | Model disagrees with market by 15+ percentage points (Watchlist) |
| `selected_edge >= 0.20` | 20+ pp disagreement (Strong Watchlist) |
| `selected_edge >= 0.24` | 24+ pp disagreement (High Edge Paper Track) |
| `market_agreement = False` | Model picks the underdog (sportsbook disagrees) |

---

## Recommendation Logic

| Condition | Recommendation |
|---|---|
| Validation negative + edge < 15% | `PAPER ONLY - DO NOT BET` |
| Validation negative + edge ≥ 15% | `PAPER ONLY \| WATCHLIST` |
| Validation negative + edge ≥ 20% | `PAPER ONLY \| STRONG WATCHLIST` |
| Validation negative + edge ≥ 24% | `PAPER ONLY \| HIGH EDGE PAPER TRACK` |
| Validation positive + edge ≥ 15% | `WATCHLIST` |
| Validation positive + edge ≥ 20% | `STRONG WATCHLIST` |
| Validation positive + edge ≥ 24% | `HIGH EDGE PAPER TRACK` |

---

## Walk-Forward Validation Status

Walk-forward validation tests the model on genuinely unseen data by training on earlier months and predicting later months.

| Window | Train | Test | Games | ROI (All picks) |
|---|---|---|---|---|
| Window 1 | March + April 2026 | May 2026 | 417 | **-6.94%** |
| Window 2 | March–May 2026 | June 2026 | 43 | **-38.20%** |

**Result: FAIL. No filter is positive in both windows.**

### Root Cause

The in-sample backtest appeared profitable because team stats were computed using all historical games — including future games in the test set. This is look-ahead bias: the model described the past rather than predicting the future.

In the walk-forward test, this is corrected: team stats are built only from training months, then applied to unseen test months. The edge disappears entirely.

The market (sportsbook) has better information than season-aggregate stats alone (current form, pitching matchups, injuries, rest). When the model disagrees with the market, the market is usually right.

### What Needs to Improve

1. **Rolling team stats** — use last 20–30 games instead of season-to-date averages
2. **Recency weighting** — recent games should count more than March games
3. **Pitcher-level features** — starting pitcher ERA/WHIP is the single biggest predictor in MLB

**Do not start paper trading until walk-forward ROI is positive in at least one window.**

---

## Daily Schedule

The system is designed to run at three times per day via Windows Task Scheduler:

| Time | Purpose |
|---|---|
| 6:00 AM | Full pipeline run + morning picks alert |
| 12:00 PM | Midday refresh (odds may have shifted) |
| 3:00 PM | Afternoon alert before evening games start |

See `task_scheduler_setup.txt` for setup commands.

---

## Setup

### 1. Install dependencies

```bash
pip install pandas requests openpyxl
```

### 2. Set API key

```bash
set ODDS_API_KEY=your_key_here
```

Or save it to `API_KEY.txt` — the model reads both.

### 3. Configure email alerts

Edit `email_alert.py` or set environment variables:

```bash
set SPORTSMODEL_SMTP_USER=youremail@gmail.com
set SPORTSMODEL_SMTP_PASS=your_16char_app_password
set SPORTSMODEL_RECIPIENTS=youremail@gmail.com,other@gmail.com
set SPORTSMODEL_SMS_GATE=3125550100@vtext.com
```

### 4. Register Task Scheduler jobs

Run the commands in `task_scheduler_setup.txt` as Administrator.

### 5. Manual run

```bash
# Full pipeline (no API call)
python daily_run.py

# Fetch fresh odds first (uses API quota)
python daily_run.py --fetch-odds

# Regenerate report + alert only
python daily_run.py --report-only
```

---

## File Structure

```
SportsModel/
├── main.py                        Odds scanner (live data)
├── build_mlb_features.py          Feature extraction from DB
├── mlb_pick_engine.py             FROZEN model — do not modify
├── backtest_mlb.py                Historical outcome join
├── profitability_test.py          ROI calculator
├── edge_analysis.py               Segmented edge analysis
├── walk_forward_validation.py     Out-of-sample validation
├── generate_daily_report.py       Daily report generator
├── email_alert.py                 Email/SMS alert sender
├── daily_run.py                   Pipeline orchestrator
├── config.yaml                    API and system config
├── task_scheduler_setup.txt       Windows Task Scheduler commands
│
├── mlb_features.csv               Historical game data
├── mlb_picks.csv                  All historical picks + edge scores
├── edge_analysis.csv              Full segmented analysis
├── walk_forward_results.csv       Walk-forward game-level results
├── walk_forward_summary.csv       Walk-forward filter summary
├── daily_report.csv               Today's picks (latest run)
│
├── logs/                          daily_run_YYYY-MM-DD.log
├── daily_reports/                 daily_report_YYYY-MM-DD.csv
└── alerts/                        alert_YYYY-MM-DD_HHMM.txt
```

---

## Constants (DO NOT MODIFY)

```python
HOME_FIELD_ADVANTAGE = 3.0
SCORE_SCALE          = 15.0
BET_SIZE             = 100
```

These constants are frozen pending a positive walk-forward validation result. Any change to these values requires re-running the full walk-forward validation before drawing conclusions.


---

## Sprint 1 — Canonical Prediction Ledger

The development branch `sportsmodel-pro/sprint-1-ledger` adds an additive SQLite
ledger for paper-only tracking:

- `events` stores one normalized event and its provider ID.
- `model_versions` separates scanner signals from MLB model predictions.
- `predictions` keeps one canonical entry per event/model/market/selection/line.
  Later scans increment `observation_count` instead of creating duplicate picks.
- `results` stores final scores retrieved from The Odds API.
- `settlements` grades moneylines, spreads, totals, and pushes exactly once.

The original `line_snapshots` table remains the full line-movement history. Existing
tables are not deleted or rewritten.

### Run and verify

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
python main.py
python settle_predictions.py --days-from 3
```

`daily_run.py` now runs settlement automatically. Re-running settlement is safe:
the same prediction cannot receive duplicate settlement rows.

Daily reporting no longer substitutes historical games when no live games are
available. It removes a stale `daily_report.csv` rather than presenting old picks
as current.


## SportsModel HQ Sync

Sprint 2 can publish the canonical paper ledger to SportsModel HQ after every
odds scan and settlement run. The sync is read-only from the model's perspective
and never includes provider API keys or personal information.

Set the bridge credential only in the runtime environment:

```bash
SPORTSMODEL_HQ_TOKEN=your_private_bridge_token
SPORTSMODEL_HQ_SITES_TOKEN=your_private_site_access_token
SPORTSMODEL_HQ_URL=https://sportsmodel-hq.deznack.chatgpt.site
```

The bridge token authenticates the ingestion route. The Sites token allows the
machine-to-machine request through the owner-only website gate. Both are stored
as encrypted Codespaces secrets and neither is written to the repository.

If the bridge token is absent, the pipeline logs that HQ sync is skipped and
continues normally. A failed HQ request also never invalidates a completed model
run.
