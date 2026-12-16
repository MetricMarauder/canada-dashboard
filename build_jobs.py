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

from statcan_ingest import CLEAN_DIR, clean_table, download_table, get_metadata_many, read_table

JOBS_PATH = os.path.join(CLEAN_DIR, "jobs.csv")
SOURCES_PATH = os.path.join(CLEAN_DIR, "jobs_sources.json")

# 14-10-0444-01: job vacancies and average offered hourly wage by occupation (NOC 2021),
# quarterly, not seasonally adjusted, 2015 on. Its occupation list runs from all
# occupations down to unit groups; we keep the 10 broad categories and the major groups.
PID = "14100444"
GEOS = ["Ontario", "Canada"]
LEVELS = {1: "broad", 2: "major"}   # digits in the NOC code -> level name


def load_sources():
    if os.path.exists(SOURCES_PATH):
        with open(SOURCES_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def tidy(table):
    """Cleaned StatCan rows -> one row per quarter, region and occupation: vacancies, wage."""
    noc = table["national_occupational_classification"]
    code = noc.str.extract(r"\[(\d+)\]\s*$")[0]
    total = noc.str.lower().str.startswith("total")
    level = code.str.len().map(LEVELS)
    keep = total | level.notna()
    rows = table[keep].assign(
        noc_code=code[keep].fillna("T"),
        level=level[keep].fillna("total"),
        occupation=noc[keep].str.replace(r"\s*\[\d+\]\s*$", "", regex=True),
    )
    stat = rows["statistics"].str.lower()
    rows = rows.assign(measure=None)
    rows.loc[stat.str.contains("vacanc"), "measure"] = "vacancies"
    rows.loc[stat.str.contains("wage"), "measure"] = "wage"
    rows = rows.dropna(subset=["measure"])
    wide = (rows.pivot_table(index=["ref_date", "geo", "level", "noc_code", "occupation"],
                             columns="measure", values="value", aggfunc="first")
            .reset_index())
    wide.columns.name = None
    for column in ("vacancies", "wage"):
        if column not in wide:
            wide[column] = float("nan")
    return wide.sort_values(["geo", "level", "noc_code", "ref_date"])[
        ["ref_date", "geo", "level", "noc_code", "occupation", "vacancies", "wage"]]


def fetch(force=False):
    """Download the table if StatCan has a new release. Returns True if jobs.csv changed."""
    meta = get_metadata_many([PID])[PID]
    previous = load_sources().get(PID, {})
    if not force and os.path.exists(JOBS_PATH) and previous.get("release_time") == meta["releaseTime"]:
        print(f"[{PID}] no new release since the last build ({meta['releaseTime']})")
        return False

    zip_path = download_table(PID, force=force, meta=meta)
    table = clean_table(read_table(zip_path, filters={"GEO": GEOS}))
    print(f"[{PID}] statistics: {sorted(table['statistics'].unique())}")
    jobs = tidy(table)
    print(f"[{PID}] {len(jobs):,} rows: " + ", ".join(
        f"{lvl} {n}" for lvl, n in jobs.groupby("level")["noc_code"].nunique().items()))
    os.makedirs(CLEAN_DIR, exist_ok=True)
    jobs.to_csv(JOBS_PATH, index=False, date_format="%Y-%m-%d")
    with open(SOURCES_PATH, "w", encoding="utf-8") as f:
        json.dump({PID: {"title": meta["cubeTitleEn"], "release_time": meta["releaseTime"]}},
                  f, indent=2)
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--force", action="store_true", help="re-download and rebuild")
    args = parser.parse_args(argv)
    fetch(force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
