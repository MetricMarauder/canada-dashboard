"""
Automated pipeline for the StatCan dashboard project.

Normal mode (scheduled / cron):
    python pipeline.py
        1. Auto-seeds tracked_tables.json with any table already sitting
           under data/{name}/content/{pid}.csv that isn't registered yet
           (e.g. gdp_industry downloaded earlier via statscan_datagrabber.py).
        2. For every tracked table, checks StatCan's metadata endpoint for
           a new release; fetches + cleans + stores only what's new.

Local test mode (no network calls):
    python pipeline.py --test gdp_industry
        Loads the CSV already sitting on disk for that table, runs clean()
        and analyse() directly, and saves the cleaned parquet — useful to
        confirm the pipeline logic works before waiting on a real fetch/
        release-time check.
"""

import os
import re
import sys
import json
import requests
import pandas as pd

from config import load_tracked_tables, add_tracked_table, get_table_metadata
from statscan_datagrabber import data_grabber
from analysis import clean
from analyse import analyse

DATA_DIR = "data"
CLEAN_DIR = os.path.join(DATA_DIR, "clean")
STATE_PATH = os.path.join(DATA_DIR, "pipeline_state.json")


# ────────────────────────────────────────────────────────────────
# Auto-seed: register already-downloaded tables with zero input
# ────────────────────────────────────────────────────────────────

def find_local_csv(name):
    """Find the main (non-metadata) CSV inside data/{name}/content/."""
    content_path = os.path.join(DATA_DIR, name, "content")
    if not os.path.isdir(content_path):
        return None
    for file in os.listdir(content_path):
        if file.endswith(".csv") and not file.endswith("_MetaData.csv"):
            return os.path.join(content_path, file)
    return None


def auto_seed_tracked_tables():
    """
    Scan data/*/content/ for tables downloaded outside the config system
    (e.g. via statscan_datagrabber.py directly) and register them, so the
    normal fetch loop below picks them up automatically.
    """
    if not os.path.exists(DATA_DIR):
        return

    tracked = load_tracked_tables()

    for name in os.listdir(DATA_DIR):
        if name in ("clean",):
            continue  # not a table folder
        content_path = os.path.join(DATA_DIR, name, "content")
        if not os.path.isdir(content_path):
            continue  # loose CSVs like unemployment_by_age.csv don't match this pattern

        if name in tracked:
            continue  # already registered

        csv_path = find_local_csv(name)
        if csv_path is None:
            continue

        pid = re.sub(r"\.csv$", "", os.path.basename(csv_path))
        add_tracked_table(name, pid)
        tracked[name] = pid


# ────────────────────────────────────────────────────────────────
# State tracking (so we skip tables with no new release)
# ────────────────────────────────────────────────────────────────

def _load_state():
    if not os.path.exists(STATE_PATH):
        return {}
    with open(STATE_PATH, "r") as f:
        return json.load(f)


def _save_state(state):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)


def get_release_time(pid):
    """Query StatCan for a table's latest release timestamp, without downloading it."""
    url = "https://www150.statcan.gc.ca/t1/wds/rest/getCubeMetadata"
    try:
        resp = requests.post(url, json=[{"productId": pid}], timeout=30)
        resp.raise_for_status()
        payload = resp.json()[0]["object"]
        return payload.get("releaseTime")
    except Exception as e:
        print(f"  Could not check metadata for PID {pid}: {e}")
        return None


# ────────────────────────────────────────────────────────────────
# Normal scheduled run: fetch + clean + store what's changed
# ────────────────────────────────────────────────────────────────

def run_pipeline():
    auto_seed_tracked_tables()

    tables = load_tracked_tables()
    state = _load_state()

    if not tables:
        print("No tables tracked yet. Run add_table.py first.")
        return

    os.makedirs(CLEAN_DIR, exist_ok=True)

    for name, pid in tables.items():
        print(f"\n--- {name} (PID {pid}) ---")

        latest_release = get_release_time(pid)
        last_seen = state.get(name, {}).get("release_time")

        if latest_release is not None and latest_release == last_seen:
            print("  No new data since last run, skipping.")
            continue

        print("  New data detected (or first run) — fetching...")
        raw_df = data_grabber(name, pid)

        if raw_df.empty:
            print(f"  Fetch failed for {name}, leaving state unchanged.")
            continue

        cleaned_df = clean(raw_df, verbose=False)

        out_path = os.path.join(CLEAN_DIR, f"{name}.parquet")
        cleaned_df.to_parquet(out_path, index=False)
        print(f"  ✓ Saved {len(cleaned_df)} rows -> {out_path}")

        state[name] = {"release_time": latest_release}
        _save_state(state)

    print("\nPipeline run complete.")


# ────────────────────────────────────────────────────────────────
# Local test mode: no network, use whatever's already on disk
# ────────────────────────────────────────────────────────────────

def run_local_test(name):
    auto_seed_tracked_tables()

    csv_path = find_local_csv(name)
    if csv_path is None:
        print(f"Could not find a downloaded CSV for '{name}' under "
              f"data/{name}/content/. Run statscan_datagrabber.py or "
              f"the normal pipeline first.")
        return

    print(f"[1/4] Loading {csv_path} ...")
    raw_df = pd.read_csv(csv_path, low_memory=False)
    print(f"  {len(raw_df)} raw rows loaded")

    print("\n[2/4] Cleaning ...")
    cleaned_df = clean(raw_df, verbose=True)

    if cleaned_df.empty:
        print("Cleaned dataframe is empty — check STATUS filter or column names.")
        return

    print("\n[3/4] Saving to data/clean/ ...")
    os.makedirs(CLEAN_DIR, exist_ok=True)
    out_path = os.path.join(CLEAN_DIR, f"{name}.parquet")
    cleaned_df.to_parquet(out_path, index=False)
    print(f"  ✓ Saved {len(cleaned_df)} rows -> {out_path}")

    print("\n[4/4] Running analysis ...")
    meta = get_table_metadata(name)
    print(f"  Using metadata: {meta}")
    results = analyse(cleaned_df, show_plots=True, verbose=True)

    print("\n✓ Local test complete. Top dimension:", results["top_dimension"])
    return results


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--test":
        run_local_test(sys.argv[2])
    else:
        run_pipeline()