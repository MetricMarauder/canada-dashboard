"""
Persistent config for tracked StatCan tables.

Tables are stored in a JSON file so they survive across runs and can be
added programmatically (via add_table.py) without ever editing this file.

TABLE_METADATA below is the one thing you DO edit by hand, once per table,
right after adding it — it tells the dashboard which column is the
"breakdown dimension" and what label to show on KPI cards, since StatCan
tables don't standardize dimension column names across topics.
"""

import json
import os

CONFIG_PATH = os.path.join("data", "tracked_tables.json")


# ────────────────────────────────────────────────────────────────
# Per-table display metadata — add one entry here whenever you add
# a new table via add_table.py. Column names must match what clean()
# outputs (snake_case, from pyjanitor's clean_names()).
# ────────────────────────────────────────────────────────────────
TABLE_METADATA = {
    "gdp_by_industry": {
        "dimension_col": "north_american_industry_classification_system_naics",
        "kpi_label": "GDP",
        "unit": "$",
    },
    "unemployment_by_industry": {
        "dimension_col": "industry",
        "kpi_label": "Unemployment Rate",
        "unit": "%",
    },
}


def get_table_metadata(name):
    """
    Return display metadata for a tracked table, or a sensible default
    if it hasn't been configured yet (so the dashboard doesn't crash on
    a newly-added table before you've set its metadata).
    """
    return TABLE_METADATA.get(name, {
        "dimension_col": None,
        "kpi_label": name.replace("_", " ").title(),
        "unit": "",
    })


# ────────────────────────────────────────────────────────────────
# Tracked-table persistence (name -> pid), auto-updating JSON store
# ────────────────────────────────────────────────────────────────

def _ensure_config_exists():
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w") as f:
            json.dump({}, f, indent=2)


def load_tracked_tables():
    """Return dict of {name: pid} currently tracked."""
    _ensure_config_exists()
    with open(CONFIG_PATH, "r") as f:
        return json.load(f)


def add_tracked_table(name, pid):
    """
    Add or update a tracked table. Call this once, when you decide to
    start tracking a table (e.g. after using pid_search). The pipeline
    will pick it up on every future run with no further input needed.

    Note: after adding, also add an entry to TABLE_METADATA above so the
    dashboard knows which column to break down by.
    """
    tables = load_tracked_tables()
    name = name.lower().strip().replace(" ", "_")
    tables[name] = str(pid)
    with open(CONFIG_PATH, "w") as f:
        json.dump(tables, f, indent=2)
    print(f"✓ Now tracking '{name}' (PID {pid})")
    if name not in TABLE_METADATA:
        print(f"  Note: add '{name}' to TABLE_METADATA in config.py so the "
              f"dashboard knows its dimension column and KPI label.")
    return tables


def remove_tracked_table(name):
    """Stop tracking a table."""
    tables = load_tracked_tables()
    name = name.lower().strip().replace(" ", "_")
    if name in tables:
        del tables[name]
        with open(CONFIG_PATH, "w") as f:
            json.dump(tables, f, indent=2)
        print(f"✓ Removed '{name}' from tracked tables")
    else:
        print(f"'{name}' was not being tracked")
    return tables
