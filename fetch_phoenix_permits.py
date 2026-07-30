import pandas as pd
import urllib.request
from pathlib import Path

OUTPUT_PATH = Path("data/phoenix_permits_api.csv")

URL = "https://www.phoenixopendata.com/dataset/phoenix-az-building-permit-data/resource/1c61b4b2-1968-4c4b-8ff8-eb44f573e47a/download/building-permit-data.csv"

def fetch_phoenix_permits():
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    print("Fetching Phoenix permit data...")

    # Pretend to be a browser
    request = urllib.request.Request(
        URL,
        headers={
            "User-Agent": "Mozilla/5.0"
        }
    )

    with urllib.request.urlopen(request) as response:
        df = pd.read_csv(response)

    df.to_csv(OUTPUT_PATH, index=False)

    print(f"Saved {len(df)} records to {OUTPUT_PATH}")
    print("\nColumns found:")
    for col in df.columns:
        print(f"- {col}")

if __name__ == "__main__":
    fetch_phoenix_permits()