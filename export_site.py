"""
Export the KPI dashboard as a static website (for GitHub Pages).

GitHub Pages can't run Python, so this writes the KPI data to site/data.json and
copies site_template/index.html next to it; the page draws every chart in the
browser with Plotly.js. Only the finished page and data are published, not the code.

    python export_site.py              # write site/index.html + site/data.json
    python export_site.py --publish    # ...then commit and push them to the public repo

site/ is a checkout of the public repo (SITE_REPO); --publish clones it on first use.
Run build_kpis.py first if you want the latest StatCan data.
"""

import argparse
import json
import os
import shutil
import subprocess

import pandas as pd

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
KPI_PATH = os.path.join(PROJECT_DIR, "data", "clean", "kpis.parquet")
SOURCES_PATH = os.path.join(PROJECT_DIR, "data", "clean", "kpis_sources.json")
TEMPLATE = os.path.join(PROJECT_DIR, "site_template", "index.html")
SITE_DIR = os.path.join(PROJECT_DIR, "site")
SITE_REPO = "MetricMarauder/canada-dashboard"

# The CPI index itself isn't charted (inflation_rate is), so leave it out to keep the file small.
SKIP_KPIS = {"cpi"}
FREQ_STEP = {"monthly": ("M", 1), "quarterly": ("Q", 3), "annual": ("A", 12)}


def compact_number(value):
    """Round to 6 significant figures (plenty for charts) and drop a pointless '.0'."""
    if pd.isna(value):
        return None
    rounded = float(f"{value:.6g}")
    return int(rounded) if rounded.is_integer() else rounded


def series_records(kpis):
    """
    One record per (kpi, category, region): start month, frequency and a list of values,
    one per period with null for gaps, so dates don't have to be repeated in the file.
    """
    out = {}
    for (kpi, category, geo), rows in kpis.groupby(["kpi", "category", "geo"]):
        frequency = rows["frequency"].iloc[0]
        code, months = FREQ_STEP[frequency]
        rows = rows.sort_values("ref_date")
        start = rows["ref_date"].iloc[0]
        index = ((rows["ref_date"].dt.year - start.year) * 12
                 + rows["ref_date"].dt.month - start.month) // months
        values = [None] * (int(index.iloc[-1]) + 1)
        for i, v in zip(index, rows["value"]):
            values[int(i)] = compact_number(v)
        out[f"{kpi}|{category}|{geo}"] = {"s": f"{start:%Y-%m}", "f": code, "v": values}
    return out


def export():
    kpis = pd.read_parquet(KPI_PATH)
    kpis = kpis[~kpis["kpi"].isin(SKIP_KPIS)]
    with open(SOURCES_PATH, encoding="utf-8") as f:
        sources = json.load(f)

    geos = (kpis[["geo", "geo_code", "geo_level"]].drop_duplicates("geo")
            .assign(order=lambda d: d["geo_level"].map({"country": 0, "province": 1, "territory": 2}))
            .sort_values(["order", "geo"]))
    data = {
        "built": pd.Timestamp.now().isoformat(timespec="minutes"),
        "sources": sources,
        "regions": [{"name": r.geo, "code": r.geo_code, "level": r.geo_level}
                    for r in geos.itertuples()],
        "kpis": {k: {"label": g["kpi_label"].iloc[0], "unit": g["unit"].iloc[0],
                     "pid": g["source_pid"].iloc[0]}
                 for k, g in kpis.groupby("kpi")},
        "industries": sorted(kpis.loc[kpis["kpi"] == "employment", "category"].unique()),
        "series": series_records(kpis),
    }

    os.makedirs(SITE_DIR, exist_ok=True)
    with open(os.path.join(SITE_DIR, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    shutil.copyfile(TEMPLATE, os.path.join(SITE_DIR, "index.html"))
    size = os.path.getsize(os.path.join(SITE_DIR, "data.json")) / 1e6
    print(f"Wrote {SITE_DIR}/index.html and data.json ({len(data['series'])} series, {size:.1f} MB)")


def git(*args):
    subprocess.run(["git", "-C", SITE_DIR, *args], check=True)


def publish():
    if not os.path.isdir(os.path.join(SITE_DIR, ".git")):
        # Clone into a temp folder and move the .git in, keeping any files already exported.
        temp = SITE_DIR + "_clone"
        subprocess.run(["gh", "repo", "clone", SITE_REPO, temp], check=True)
        shutil.move(os.path.join(temp, ".git"), os.path.join(SITE_DIR, ".git"))
        shutil.rmtree(temp)
    export()
    git("add", "index.html", "data.json")
    if subprocess.run(["git", "-C", SITE_DIR, "diff", "--cached", "--quiet"]).returncode == 0:
        print("Site unchanged; nothing to publish.")
        return
    git("commit", "-m", f"Update dashboard ({pd.Timestamp.now():%Y-%m-%d})")
    git("push")
    owner, name = SITE_REPO.split("/")
    print(f"Published: https://{owner.lower()}.github.io/{name}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--publish", action="store_true",
                        help=f"commit and push the site to github.com/{SITE_REPO}")
    args = parser.parse_args()
    publish() if args.publish else export()
