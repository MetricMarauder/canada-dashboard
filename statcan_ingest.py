"""
Generic Statistics Canada ingester: any table PID -> one cleaned Parquet file.

Usage
-----
    python statcan_ingest.py 17100009                 # one table
    python statcan_ingest.py 17100009 36100222        # several tables
    python statcan_ingest.py --search "population"    # find a PID first
    python statcan_ingest.py 17100009 --force         # re-download even if unchanged

From Python
-----------
    from statcan_ingest import ingest
    df = ingest("17100009")                           # cleaned DataFrame
    df = ingest("14100287", filters={"GEO": ["Ontario"]})  # filter big tables while reading

What you get (data/clean/<pid>.parquet)
--------------------------------------
One row per observation with snake_case columns:

    ref_date      datetime  start of the period (2024 -> 2024-01-01, 2024-03 -> 2024-03-01)
    geo           str       geography (Canada, Ontario, ...)
    <dimensions>  str       one column per table-specific dimension (e.g. prices, estimates)
    uom           str       unit of measure as StatCan labels it (Dollars, Persons, Percentage)
    scalar_factor str       units / thousands / millions ... (already applied to `value`)
    value         float     the number, multiplied out to real units
    status        str       StatCan quality flag ('' = normal, 'E' = use with caution, ...)
    vector        str       StatCan series ID (handy for joining / looking up a series)

Raw downloads (zips) are kept in data/raw/<pid>/ and only re-downloaded when StatCan
publishes a newer release.
"""

import argparse
import json
import os
import re
import sys
import time
from zipfile import ZipFile

import pandas as pd
import requests

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(PROJECT_DIR, "data", "raw")
CLEAN_DIR = os.path.join(PROJECT_DIR, "data", "clean")

WDS = "https://www150.statcan.gc.ca/t1/wds/rest"

# StatCan housekeeping columns we don't need downstream.
DROP_COLUMNS = {"dguid", "uom_id", "scalar_id", "coordinate", "symbol",
                "terminated", "decimals"}

# SCALAR_ID is a power of ten: 0 = units, 3 = thousands, 6 = millions, 9 = billions.
# (Using the ID is more reliable than parsing the SCALAR_FACTOR text.)


# ────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────

def normalize_pid(pid):
    """Accept '17-10-0009-01', '1710000901', '17100009' or 17100009 -> '17100009'."""
    digits = re.sub(r"\D", "", str(pid))
    if len(digits) == 10:          # table number with the '-01' view suffix
        digits = digits[:8]
    if len(digits) != 8:
        raise ValueError(f"Not a valid StatCan table ID: {pid!r}")
    return digits


def snake_case(name):
    name = re.sub(r"[^0-9a-zA-Z]+", "_", str(name)).strip("_").lower()
    return name


def wds_json(method, path, attempts=4, **kwargs):
    """
    Call StatCan's web data service and return the decoded JSON.
    When several requests arrive close together StatCan sometimes answers with an
    HTML page instead of JSON; wait a little and try again when that happens.
    """
    for attempt in range(attempts):
        r = requests.request(method, f"{WDS}/{path}", timeout=30, **kwargs)
        r.raise_for_status()
        try:
            return r.json()
        except ValueError:
            if attempt == attempts - 1:
                raise RuntimeError(f"StatCan returned a web page instead of data for {path} "
                                   f"after {attempts} tries; it may be busy, try later")
            time.sleep(2 * (attempt + 1))


def get_metadata_many(pids):
    """Metadata for several tables in one request: {pid: metadata}."""
    pids = [normalize_pid(p) for p in pids]
    payload = wds_json("POST", "getCubeMetadata",
                       json=[{"productId": int(p)} for p in pids])
    result = {}
    for pid, item in zip(pids, payload):
        if item.get("status") != "SUCCESS":
            raise ValueError(f"StatCan has no table {pid}: {item.get('object')}")
        result[pid] = item["object"]
    return result


def get_metadata(pid):
    """Return StatCan's metadata for a table (title, release time, dimensions...)."""
    return get_metadata_many([pid])[normalize_pid(pid)]


# ────────────────────────────────────────────────────────────────
# Step 1: download (only when StatCan has a newer release)
# ────────────────────────────────────────────────────────────────

def download_table(pid, force=False, meta=None):
    """
    Download a table's zip (if StatCan has a newer release). Returns the zip path.
    Pass `meta` (from get_metadata) if you already have it, to skip a request.
    """
    pid = normalize_pid(pid)
    table_dir = os.path.join(RAW_DIR, pid)
    zip_path = os.path.join(table_dir, f"{pid}.zip")
    state_path = os.path.join(table_dir, "release.json")
    os.makedirs(table_dir, exist_ok=True)

    meta = meta or get_metadata(pid)
    release = meta["releaseTime"]

    if not force and os.path.isfile(zip_path) and os.path.isfile(state_path):
        with open(state_path, encoding="utf-8") as f:
            if json.load(f).get("release_time") == release:
                print(f"[{pid}] up to date (release {release}), using cached download")
                return zip_path

    print(f"[{pid}] downloading '{meta['cubeTitleEn']}' (release {release}) ...")
    zip_url = wds_json("GET", f"getFullTableDownloadCSV/{pid}/en")["object"]

    with requests.get(zip_url, stream=True, timeout=300) as resp:
        resp.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1 << 20):
                f.write(chunk)

    # Keep the zip (much smaller than the CSV inside it; pandas reads it directly)
    # and extract just the small metadata file so you can open it to browse.
    with ZipFile(zip_path) as archive:
        names = archive.namelist()
        if f"{pid}.csv" not in names:
            raise FileNotFoundError(f"Download for {pid} did not contain {pid}.csv")
        if f"{pid}_MetaData.csv" in names:
            archive.extract(f"{pid}_MetaData.csv", table_dir)

    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "title": meta["cubeTitleEn"],
                   "release_time": release}, f, indent=2)
    return zip_path


# ────────────────────────────────────────────────────────────────
# Step 2: read (optionally filtering rows while reading, for big tables)
# ────────────────────────────────────────────────────────────────

def read_table(zip_path, filters=None, chunksize=500_000):
    """
    Read the data CSV inside a downloaded StatCan zip. `filters` maps a raw column name to the values to keep,
    e.g. {"GEO": ["Canada", "Ontario"], "Statistics": ["Estimate"]}.
    Filtering happens chunk by chunk so large tables never sit fully in memory.
    """
    pid = os.path.basename(zip_path)[:-4]
    read_opts = dict(dtype=str, encoding="utf-8-sig", keep_default_na=False)
    with ZipFile(zip_path) as archive, archive.open(f"{pid}.csv") as csv_file:
        if not filters:
            return pd.read_csv(csv_file, **read_opts)
        return _read_filtered(csv_file, filters, chunksize, read_opts)


def _read_filtered(csv_file, filters, chunksize, read_opts):
    parts = []
    for chunk in pd.read_csv(csv_file, chunksize=chunksize, **read_opts):
        missing = set(filters) - set(chunk.columns)
        if missing:
            raise KeyError(f"Filter columns not in table: {sorted(missing)}. "
                           f"Available: {list(chunk.columns)}")
        mask = pd.Series(True, index=chunk.index)
        for column, keep in filters.items():
            keep = [keep] if isinstance(keep, str) else list(keep)
            mask &= chunk[column].isin(keep)
        parts.append(chunk[mask])
    return pd.concat(parts, ignore_index=True)


# ────────────────────────────────────────────────────────────────
# Step 3: clean (works for any StatCan table)
# ────────────────────────────────────────────────────────────────

def parse_ref_date(series):
    """
    StatCan REF_DATE comes as '2024', '2024-03', '2024-03-15' or a fiscal
    year like '2023/2024'. Return the start date of each period.
    """
    s = series.astype(str).str.strip()
    s = s.str.replace(r"^(\d{4})/\d{4}$", r"\1", regex=True)    # fiscal year -> first year
    s = s.where(~s.str.fullmatch(r"\d{4}"), s + "-01-01")       # 2024 -> 2024-01-01
    s = s.where(~s.str.fullmatch(r"\d{4}-\d{2}"), s + "-01")    # 2024-03 -> 2024-03-01
    return pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")


def clean_table(raw):
    """Turn a raw StatCan DataFrame into a tidy, typed one (see module docstring)."""
    df = raw.copy()
    df.columns = [snake_case(c) for c in df.columns]

    # Numbers: value x 10^scalar_id gives real units (e.g. thousands -> x1000).
    value = pd.to_numeric(df["value"], errors="coerce")
    if "scalar_id" in df.columns:
        power = pd.to_numeric(df["scalar_id"], errors="coerce").fillna(0)
        value = value * (10.0 ** power)
    df["value"] = value

    df["ref_date"] = parse_ref_date(df["ref_date"])

    # Rows with no number (suppressed 'x', not available '..', etc.) are dropped.
    df = df.dropna(subset=["value", "ref_date"])

    df = df.drop(columns=[c for c in DROP_COLUMNS if c in df.columns])

    # Tidy text columns.
    for column in df.columns:
        if df[column].dtype == object:
            df[column] = df[column].str.strip()

    # Put the most-used columns first; dimension columns stay in StatCan's order.
    first = [c for c in ("ref_date", "geo") if c in df.columns]
    last = [c for c in ("uom", "scalar_factor", "value", "status", "vector")
            if c in df.columns]
    middle = [c for c in df.columns if c not in first + last]
    return df[first + middle + last].reset_index(drop=True)


# ────────────────────────────────────────────────────────────────
# All three steps together
# ────────────────────────────────────────────────────────────────

def ingest(pid, filters=None, force=False, save=True, meta=None):
    """
    Download (if needed), read, and clean a StatCan table.
    Saves data/clean/<pid>.parquet when `save` is True and no filters are used
    (a filtered table is a subset, so it isn't saved under the table's name).
    """
    pid = normalize_pid(pid)
    zip_path = download_table(pid, force=force, meta=meta)
    df = clean_table(read_table(zip_path, filters=filters))
    print(f"[{pid}] {len(df):,} clean rows, columns: {list(df.columns)}")

    if save and not filters:
        os.makedirs(CLEAN_DIR, exist_ok=True)
        out_path = os.path.join(CLEAN_DIR, f"{pid}.parquet")
        df.to_parquet(out_path, index=False)
        print(f"[{pid}] saved {os.path.relpath(out_path, PROJECT_DIR)}")
    return df


def search(keyword, max_results=25):
    """Find tables whose English title contains `keyword`."""
    cubes = wds_json("GET", "getAllCubesListLite")
    rows = [
        {"pid": str(t["productId"]), "title": t["cubeTitleEn"],
         "start": t.get("cubeStartDate"), "end": t.get("cubeEndDate")}
        for t in cubes
        if keyword.lower() in t.get("cubeTitleEn", "").lower()
    ]
    return pd.DataFrame(rows).head(max_results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("pids", nargs="*", help="StatCan table IDs, e.g. 17100009 or 17-10-0009-01")
    parser.add_argument("--search", help="search table titles instead of downloading")
    parser.add_argument("--force", action="store_true", help="re-download even if unchanged")
    args = parser.parse_args(argv)

    if args.search:
        with pd.option_context("display.max_colwidth", 120, "display.width", 200):
            print(search(args.search).to_string(index=False))
        return 0
    if not args.pids:
        parser.print_help()
        return 1
    for pid in args.pids:
        ingest(pid, force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
