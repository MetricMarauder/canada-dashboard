"""
Export the KPI dashboards as a static website (GitHub Pages serves it from docs/ on main).

GitHub Pages can't run Python, so this writes each page's KPI data to a data.json and
copies its page template next to it; the page draws every chart in the browser with
Plotly.js. Two pages:

    docs/index.html + data.json      Canada (site_template/index.html, from build_kpis.py;
                                     its Job market tab from build_jobs.py)
    docs/us/index.html + data.json   United States (site_template/us.html, from build_us_kpis.py)

    python export_site.py              # write both pages
    python export_site.py --publish    # ...then commit them and push (run on main)

Run build_kpis.py and build_us_kpis.py first if you want the latest data.
Live pages: https://metricmarauder.github.io/canada-dashboard/ and .../canada-dashboard/us/
"""

import argparse
import json
import os
import shutil
import subprocess

import pandas as pd

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
CLEAN_DIR = os.path.join(PROJECT_DIR, "data", "clean")
SITE_DIR = os.path.join(PROJECT_DIR, "docs")
# Page: (KPI file, sources file, template, folder under docs/)
PAGES = {
    "Canada": ("kpis.parquet", "kpis_sources.json", "index.html", ""),
    "United States": ("us_kpis.parquet", "us_kpis_sources.json", "us.html", "us"),
}
LEVEL_ORDER = {"country": 0, "province": 1, "state": 1, "district": 1, "territory": 2}
PAGES_BRANCH = "main"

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


def jobs_payload():
    """
    The Job market tab's data (Ontario, from build_jobs.py), or None if it hasn't been built.
    Each occupation's quarterly vacancies and wages are lists from its first quarter on,
    with null for quarters StatCan didn't publish.
    """
    names = ["jobs.csv", "jobs_forecast.csv", "jobs_outlook.csv", "jobs_accuracy.json", "jobs_sources.json"]
    paths = [os.path.join(CLEAN_DIR, n) for n in names]
    if not all(os.path.exists(p) for p in paths):
        return None
    read = dict(dtype={"noc_code": str})
    jobs = pd.read_csv(paths[0], parse_dates=["ref_date"], **read)
    forecast = pd.read_csv(paths[1], parse_dates=["ref_date"], **read)
    outlook = pd.read_csv(paths[2], **read)
    with open(paths[3], encoding="utf-8") as f:
        accuracy = json.load(f)
    with open(paths[4], encoding="utf-8") as f:
        pid, source = next(iter(json.load(f).items()))

    ontario = jobs[jobs["geo"] == "Ontario"]
    occupations = []
    for (level, code, name), rows in ontario.groupby(["level", "noc_code", "occupation"]):
        rows = rows.set_index("ref_date").sort_index()
        quarters = pd.date_range(rows.index[0], rows.index[-1], freq="QS")
        rows = rows.reindex(quarters)
        ahead = forecast[forecast["noc_code"] == code].sort_values("ref_date")
        occupations.append({
            "name": name, "level": level, "code": code, "s": f"{quarters[0]:%Y-%m}",
            "vac": [compact_number(v) for v in rows["vacancies"]],
            "wage": [compact_number(v) for v in rows["wage"]],
            "fc": {"s": f"{ahead['ref_date'].iloc[0]:%Y-%m}" if len(ahead) else None,
                   "v": [compact_number(v) for v in ahead["forecast"]],
                   "lo": [compact_number(v) for v in ahead["low"]],
                   "hi": [compact_number(v) for v in ahead["high"]]},
        })
    outlook_rows = [{k: (compact_number(v) if isinstance(v, float) else v) for k, v in row.items()}
                    for row in outlook.to_dict("records")]
    keep = ["champion", "champion_label", "baseline", "models", "periods", "scores_broad",
            "mean_wape_broad", "champion_vs_baseline_broad"]
    return {"source": {"pid": pid, **source}, "occupations": occupations,
            "outlook": outlook_rows, "accuracy": {k: accuracy[k] for k in keep}}


def write_overview(data, out_dir):
    """Validate the Canadian export, retaining full histories for overview metrics."""
    metrics = {"shelter_cpi", "hourly_wage", "gdp_nominal", "gdp_real", "gdp_real_monthly", "gdp_per_capita",
               "gdp_per_capita_real", "population", "unemployment_rate", "inflation_rate"}
    series = data["series"]
    for metric in metrics:
        record = series.get(f"{metric}||Canada")
        if not record or not any(v is not None for v in record["v"]):
            raise ValueError(f"Missing national series: {metric}")
    for key, record in series.items():
        if record["f"] not in {"A", "M", "Q"} or not record["v"]:
            raise ValueError(f"Invalid series: {key}")
        pd.to_datetime(record["s"], format="%Y-%m")
    if not data["sources"] or any(not s.get("release_time") for s in data["sources"].values()):
        raise ValueError("Missing StatCan release dates")
    json.dumps(data, allow_nan=False)
    overview = {k: v for k, v in data.items() if k not in ("series", "jobs")}
    overview["series"] = {k: v for k, v in series.items() if k.split("|")[0] in metrics}
    with open(os.path.join(out_dir, "overview.json"), "w", encoding="utf-8") as f:
        json.dump(overview, f, separators=(",", ":"))


def export_page(name, kpi_file, sources_file, template, folder):
    kpis = pd.read_parquet(os.path.join(CLEAN_DIR, kpi_file))
    kpis = kpis[~kpis["kpi"].isin(SKIP_KPIS)]
    with open(os.path.join(CLEAN_DIR, sources_file), encoding="utf-8") as f:
        sources = json.load(f)
    sources = sources.get("series", sources)   # the US file also holds a checksum

    geos = (kpis[["geo", "geo_code", "geo_level"]].drop_duplicates("geo")
            .assign(order=lambda d: d["geo_level"].map(LEVEL_ORDER))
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
    if name == "Canada":
        jobs = jobs_payload()
        if jobs:
            data["jobs"] = jobs

    out_dir = os.path.join(SITE_DIR, folder)
    os.makedirs(out_dir, exist_ok=True)
    if name == "Canada":
        import quality
        prior = quality.DOCS / "data.json"
        revisions = quality.validate(data, json.loads(prior.read_text()) if prior.exists() else {})
        write_overview(data, out_dir)
        for asset in ("dashboard.css", "dashboard.js", "pulse.js"):
            shutil.copyfile(os.path.join(PROJECT_DIR, "site_template", asset), os.path.join(out_dir, asset))
    with open(os.path.join(out_dir, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    shutil.copyfile(os.path.join(PROJECT_DIR, "site_template", template), os.path.join(out_dir, "index.html"))
    if name == "Canada":
        quality.finish(revisions)
    size = os.path.getsize(os.path.join(out_dir, "data.json")) / 1e6
    print(f"{name}: wrote {os.path.relpath(out_dir, PROJECT_DIR)}/index.html and data.json "
          f"({len(data['series'])} series, {size:.1f} MB)")


def export():
    for name, files in PAGES.items():
        if os.path.exists(os.path.join(CLEAN_DIR, files[0])):
            export_page(name, *files)
        else:
            print(f"{name}: no {files[0]} yet, skipped (run its build script first)")
    if os.path.isfile(os.path.join(SITE_DIR, "data.json")):
        from outlook import build
        with open(os.path.join(SITE_DIR, "outlook.html"), "w", encoding="utf-8") as report:
            report.write(build(SITE_DIR))
    # Tell GitHub Pages to serve the files as they are (no Jekyll processing).
    open(os.path.join(SITE_DIR, ".nojekyll"), "w").close()


def git(*args, check=True):
    return subprocess.run(["git", "-C", PROJECT_DIR, *args], check=check,
                          capture_output=True, text=True)


def publish():
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch != PAGES_BRANCH:
        raise SystemExit(f"You're on '{branch}'. The page is served from '{PAGES_BRANCH}': "
                         f"switch to it (git switch {PAGES_BRANCH}) and run this again.")
    export()
    git("add", "docs")
    if git("diff", "--cached", "--quiet", "--", "docs", check=False).returncode == 0:
        print("Page unchanged; nothing to publish.")
        return
    git("commit", "-m", f"Update dashboard page ({pd.Timestamp.now():%Y-%m-%d})", "--", "docs")
    git("push")
    print("Pushed. GitHub Pages updates in a minute or two: "
          "https://metricmarauder.github.io/canada-dashboard/ (and /us/)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--publish", action="store_true",
                        help=f"commit docs/ and push (must be on {PAGES_BRANCH})")
    args = parser.parse_args()
    publish() if args.publish else export()

