import pandas as pd

##################################
# CONFIG
##################################

MIN_EDGE_A = 0.04
MIN_EDGE_B = 0.02
MIN_EDGE_C = 0.01

MAX_POSITION = 0.20
MAX_TOTAL_INVESTED = 0.80

##################################
# SAMPLE DATA (REPLACE WITH API LATER)
##################################

data = [
    {"ticker": "AAPL", "price": 180, "avg_5": 185, "avg_10": 182},
    {"ticker": "MSFT", "price": 410, "avg_5": 405, "avg_10": 400},
    {"ticker": "TSLA", "price": 220, "avg_5": 235, "avg_10": 230},
    {"ticker": "NVDA", "price": 880, "avg_5": 860, "avg_10": 840},
    {"ticker": "AMZN", "price": 175, "avg_5": 178, "avg_10": 180},
]

df = pd.DataFrame(data)

##################################
# CALCULATE EDGE
##################################

def calculate_edge(
fair_prob: Optional[float],
implied_prob: Optional[float],
move_from_open: Optional[int] = None,
disagreement_bonus: float = 0.0,
) -> Optional[float]:
 if fair_prob is None or implied_prob is None:
  return None

base_edge = (fair_prob - implied_prob) * 100

movement_adjustment = 0.0
if move_from_open is not None:
# Positive movement means improving price / momentum in your favor
 if move_from_open >= 20:
  movement_adjustment = 0.50
elif move_from_open >= 10:
  movement_adjustment = 0.25
elif move_from_open <= -20:
  movement_adjustment = -0.50
elif move_from_open <= -10:
  movement_adjustment = -0.25

final_edge = base_edge + movement_adjustment + disagreement_bonusreturn 
round(final_edge, 2)

##################################
# TREND CONFIRMATION
##################################

def trend_signal(row):
    return row["avg_5"] > row["avg_10"]

df["trend"] = df.apply(trend_signal, axis=1)

##################################
# SIGNAL + TIER
##################################

def assign_signal(row):

    edge = row["edge"]
    trend = row["trend"]

    if edge >= MIN_EDGE_A and trend:
        return "BUY", "A"

    elif edge >= MIN_EDGE_B:
        return "BUY", "B"

    elif edge >= MIN_EDGE_C:
        return "HOLD", "C"

    else:
        return "SKIP", None

df[["signal", "tier"]] = df.apply(
    lambda row: pd.Series(assign_signal(row)), axis=1
)

##################################
# ALLOCATION
##################################

def calculate_allocation(row):
    if row["signal"] != "BUY":
        return 0

    alloc = row["edge"] * 2

    return min(alloc, MAX_POSITION)

df["allocation"] = df.apply(calculate_allocation, axis=1)

##################################
# NORMALIZE TOTAL ALLOCATION
##################################

total_alloc = df["allocation"].sum()

if total_alloc > MAX_TOTAL_INVESTED:
    scale = MAX_TOTAL_INVESTED / total_alloc
    df["allocation"] = df["allocation"] * scale

##################################
# CLEAN OUTPUT
##################################

df["edge_percent"] = (df["edge"] * 100).round(2)
df["allocation_percent"] = (df["allocation"] * 100).round(2)

df = df.sort_values(by="edge", ascending=False)

##################################
# OUTPUT
##################################

print("\n===== STOCK SIGNALS =====\n")
print(df[[
    "ticker",
    "price",
    "edge_percent",
    "signal",
    "tier",
    "allocation_percent"
]])

##################################
# SAVE TO EXCEL
##################################

df.to_excel("stock_signals.xlsx", index=False)

print("\nSaved to stock_signals.xlsx\n")
print("SCRIPT IS RUNNING...")