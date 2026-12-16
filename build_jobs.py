"""
Job market tracker data: Ontario job vacancies and offered wages by occupation (StatCan).

    python build_jobs.py            # download only if StatCan released new data, then rebuild
    python build_jobs.py --force    # re-download and rebuild

Step 1 (fetch) looks up the Job Vacancy and Wage Survey (JVWS) tables that break job
vacancies down by occupation, downloads them when StatCan has a newer release, and keeps
the Ontario and Canada rows in data/clean/jobs_raw.parquet. jobs_sources.json records
each table's release time, so a later run with nothing new stops after a few requests.
"""

import argparse
import json
import os
import sys

import pandas as pd

from statcan_ingest import (CLEAN_DIR, clean_table, download_table, get_metadata_many,
                            read_table, wds_json)

RAW_PATH = os.path.join(CLEAN_DIR, "jobs_raw.parquet")
SOURCES_PATH = os.path.join(CLEAN_DIR, "jobs_sources.json")
GEOS = ["Ontario", "Canada"]
QUARTERLY = 9   # StatCan frequencyCode for quarterly tables


def find_tables():
    """JVWS tables with job vacancies by occupation, quarterly (current and archived)."""
    cubes = wds_json("GET", "getAllCubesListLite")
    found = []
    for t in cubes:
        title = t.get("cubeTitleEn", "")
        low = title.lower()
        if "job vacanc" in low and "occupation" in low and t.get("frequencyCode") == QUARTERLY:
            found.append({"pid": str(t["productId"]), "title": title,
                          "start": t.get("cubeStartDate"), "end": t.get("cubeEndDate"),
                          "archived": t.get("archived")})
    return sorted(found, key=lambda t: t["pid"])


def load_sources():
    if os.path.exists(SOURCES_PATH):
        with open(SOURCES_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def fetch(force=False):
    """Download the occupation tables if any has a new release. Returns True if data changed."""
    tables = find_tables()
    if not tables:
        raise SystemExit("StatCan lists no quarterly job vacancy table by occupation")
    for t in tables:
        print(f"  found {t['pid']}  {t['start']} to {t['end']}  archived={t['archived']}  {t['title']}")
    metas = get_metadata_many([t["pid"] for t in tables])
    previous = load_sources().get("tables", {})
    if not force and os.path.exists(RAW_PATH) and all(
            previous.get(pid, {}).get("release_time") == m["releaseTime"] for pid, m in metas.items()):
        print("Job vacancy tables: no new release since the last build")
        return False

    parts, info = [], {}
    for pid, meta in metas.items():
        zip_path = download_table(pid, force=force, meta=meta)
        raw = read_table(zip_path, filters={"GEO": GEOS})
        table = clean_table(raw)
        table.insert(0, "source_pid", pid)
        print(f"[{pid}] {len(table):,} Ontario/Canada rows, columns: {list(table.columns)}")
        parts.append(table)
        info[pid] = {
            "title": meta["cubeTitleEn"], "release_time": meta["releaseTime"],
            "start": meta.get("cubeStartDate"), "end": meta.get("cubeEndDate"),
            "archived": meta.get("archiveStatusEn"),
            "dimensions": {d["dimensionNameEn"]: len(d.get("member", []))
                           for d in meta.get("dimension", [])},
        }
    raw = pd.concat(parts, ignore_index=True)
    # Dimension columns differ between tables; keep them all as text.
    for column in raw.columns:
        if raw[column].dtype == object:
            raw[column] = raw[column].fillna("")
    os.makedirs(CLEAN_DIR, exist_ok=True)
    raw.to_parquet(RAW_PATH, index=False)
    with open(SOURCES_PATH, "w", encoding="utf-8") as f:
        json.dump({"tables": info}, f, indent=2)
    print(f"Saved {len(raw):,} rows to {RAW_PATH}")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--force", action="store_true", help="re-download and rebuild")
    args = parser.parse_args(argv)
    fetch(force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
