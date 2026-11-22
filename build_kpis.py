"""
Build one dashboard-ready KPI file from Statistics Canada tables.

    python build_kpis.py            # download what changed, rebuild the KPI files
    python build_kpis.py --force    # re-download every source table

Outputs (in data/clean/)
------------------------
kpis.parquet / kpis.csv   every KPI, every region, every period (long / tidy format)
kpis_latest.csv           one row per KPI x region: latest value and change vs a year earlier

Columns in kpis.*:
    kpi          short id, e.g. gdp_nominal, unemployment_rate
    kpi_label    human-readable name for charts
    geo          Canada or a province / territory name
    geo_code     CA, ON, QC, ...
    geo_level    country / province / territory
    ref_date     start of the period
    frequency    monthly / quarterly / annual
    value        the number in real units (dollars, persons, percent)
    unit         what `value` is measured in
    source_pid   the StatCan table it came from (or 'derived')

KPIs and their sources
----------------------
gdp_real_monthly      Canada real GDP, monthly           36-10-0434-01  all industries, chained 2017 $, seasonally adj. at annual rates
gdp_nominal           GDP by province, annual            36-10-0222-01  GDP at market prices, current $
gdp_real              GDP by province, annual            36-10-0222-01  GDP at market prices, chained 2017 $
population            Population by province, quarterly  17-10-0009-01
gdp_per_capita        nominal GDP / July 1 population    derived
gdp_per_capita_real   real GDP / July 1 population       derived
unemployment_rate     Unemployment rate by province      14-10-0287-01  15+, both genders, seasonally adjusted, monthly
                      (the Labour Force Survey does not cover the territories)

To add a KPI: pick a table (python statcan_ingest.py --search "..."), look at its
columns, and add an entry to KPI_SPECS below.
"""

import argparse
import os
import sys

import pandas as pd

from statcan_ingest import CLEAN_DIR, PROJECT_DIR, ingest

GEO_CODES = {
    "Canada": ("CA", "country"),
    "Newfoundland and Labrador": ("NL", "province"),
    "Prince Edward Island": ("PE", "province"),
    "Nova Scotia": ("NS", "province"),
    "New Brunswick": ("NB", "province"),
    "Quebec": ("QC", "province"),
    "Ontario": ("ON", "province"),
    "Manitoba": ("MB", "province"),
    "Saskatchewan": ("SK", "province"),
    "Alberta": ("AB", "province"),
    "British Columbia": ("BC", "province"),
    "Yukon": ("YT", "territory"),
    "Northwest Territories": ("NT", "territory"),
    "Nunavut": ("NU", "territory"),
}

# Each spec: which table, which rows (column -> value), and how to label the result.
# Column names here are the cleaned snake_case names from statcan_ingest.clean_table.
KPI_SPECS = [
    {
        "kpi": "gdp_real_monthly",
        "kpi_label": "Real GDP, monthly (Canada)",
        "pid": "36100434",
        "frequency": "monthly",
        "unit": "chained 2017 dollars, annualized",
        "where": {
            "north_american_industry_classification_system_naics": "All industries [T001]",
            "seasonal_adjustment": "Seasonally adjusted at annual rates",
            "prices": "Chained (2017) dollars",
        },
    },
    {
        "kpi": "gdp_nominal",
        "kpi_label": "GDP (current dollars)",
        "pid": "36100222",
        "frequency": "annual",
        "unit": "dollars",
        "where": {
            "estimates": "Gross domestic product at market prices",
            "prices": "Current prices",
        },
    },
    {
        "kpi": "gdp_real",
        "kpi_label": "Real GDP (chained 2017 dollars)",
        "pid": "36100222",
        "frequency": "annual",
        "unit": "chained 2017 dollars",
        "where": {
            "estimates": "Gross domestic product at market prices",
            "prices": "Chained (2017) dollars",
        },
    },
    {
        "kpi": "population",
        "kpi_label": "Population",
        "pid": "17100009",
        "frequency": "quarterly",
        "unit": "persons",
        "where": {},
    },
    {
        "kpi": "unemployment_rate",
        "kpi_label": "Unemployment rate",
        "pid": "14100287",
        "frequency": "monthly",
        "unit": "percent",
        "where": {
            "labour_force_characteristics": "Unemployment rate",
            "gender": "Total - Gender",
            "age_group": "15 years and over",
            "statistics": "Estimate",
            "data_type": "Seasonally adjusted",
        },
        # This table is ~60 MB zipped; filter while reading (raw StatCan column names).
        "read_filters": {
            "Labour force characteristics": ["Unemployment rate"],
            "Gender": ["Total - Gender"],
            "Age group": ["15 years and over"],
            "Statistics": ["Estimate"],
            "Data type": ["Seasonally adjusted"],
        },
    },
]

OUTPUT_COLUMNS = ["kpi", "kpi_label", "geo", "geo_code", "geo_level", "ref_date",
                  "frequency", "value", "unit", "source_pid"]


def extract_kpi(spec, table):
    """Select one KPI's rows from a cleaned table and put them in the KPI layout."""
    rows = table
    for column, wanted in spec["where"].items():
        if column not in rows.columns:
            raise KeyError(f"{spec['kpi']}: column '{column}' not in table "
                           f"{spec['pid']} (has {list(rows.columns)})")
        rows = rows[rows[column] == wanted]
    if rows.empty:
        raise ValueError(f"{spec['kpi']}: no rows matched {spec['where']} "
                         f"in table {spec['pid']}")

    out = rows[["geo", "ref_date", "value"]].copy()
    # A KPI must have exactly one number per region and period.
    duplicates = out.duplicated(["geo", "ref_date"]).sum()
    if duplicates:
        raise ValueError(f"{spec['kpi']}: {duplicates} duplicate geo/date rows; "
                         f"add more conditions to 'where'")
    out["kpi"] = spec["kpi"]
    out["kpi_label"] = spec["kpi_label"]
    out["frequency"] = spec["frequency"]
    out["unit"] = spec["unit"]
    out["source_pid"] = spec["pid"]
    return out


def per_capita(kpis, gdp_kpi, new_kpi, label, unit):
    """Annual GDP divided by the July 1 population of the same year and region."""
    gdp = kpis[kpis["kpi"] == gdp_kpi][["geo", "ref_date", "value"]]
    pop = kpis[(kpis["kpi"] == "population") & (kpis["ref_date"].dt.month == 7)]
    pop = pop.assign(ref_date=pop["ref_date"].dt.to_period("Y").dt.to_timestamp())
    merged = gdp.merge(pop[["geo", "ref_date", "value"]],
                       on=["geo", "ref_date"], suffixes=("_gdp", "_pop"))
    out = merged[["geo", "ref_date"]].copy()
    out["value"] = merged["value_gdp"] / merged["value_pop"]
    out["kpi"] = new_kpi
    out["kpi_label"] = label
    out["frequency"] = "annual"
    out["unit"] = unit
    out["source_pid"] = "derived"
    return out


def add_geo_columns(kpis):
    # Keep current provinces/territories only (drops e.g. 'Outside Canada' and the
    # pre-1999 'Northwest Territories including Nunavut').
    kpis = kpis[kpis["geo"].isin(GEO_CODES)].copy()
    kpis["geo_code"] = kpis["geo"].map(lambda g: GEO_CODES[g][0])
    kpis["geo_level"] = kpis["geo"].map(lambda g: GEO_CODES[g][1])
    return kpis


def latest_snapshot(kpis):
    """Latest value per KPI x region, plus the value one year earlier and the change."""
    kpis = kpis.sort_values("ref_date")
    latest = kpis.groupby(["kpi", "geo"], as_index=False).tail(1).copy()
    year_ago = kpis[["kpi", "geo", "ref_date", "value"]].copy()
    year_ago["ref_date"] = year_ago["ref_date"] + pd.DateOffset(years=1)
    latest = latest.merge(year_ago.rename(columns={"value": "value_year_ago"}),
                          on=["kpi", "geo", "ref_date"], how="left")
    rate_like = latest["unit"] == "percent"
    latest["change_year_ago"] = latest["value"] - latest["value_year_ago"]
    latest["pct_change_year_ago"] = (latest["value"] / latest["value_year_ago"] - 1) * 100
    # For a rate, "% change" is misleading; report the percentage-point change instead.
    latest.loc[rate_like, "pct_change_year_ago"] = float("nan")
    return latest.sort_values(["kpi", "geo_level", "geo"]).reset_index(drop=True)


def build(force=False):
    tables = {}
    parts = []
    for spec in KPI_SPECS:
        pid = spec["pid"]
        filters = spec.get("read_filters")
        key = (pid, repr(sorted((filters or {}).items())))   # reuse a table across KPIs
        if key not in tables:
            tables[key] = ingest(pid, filters=filters, force=force)
        parts.append(extract_kpi(spec, tables[key]))

    kpis = pd.concat(parts, ignore_index=True)
    kpis = pd.concat([
        kpis,
        per_capita(kpis, "gdp_nominal", "gdp_per_capita",
                   "GDP per capita (current dollars)", "dollars per person"),
        per_capita(kpis, "gdp_real", "gdp_per_capita_real",
                   "Real GDP per capita (chained 2017 dollars)",
                   "chained 2017 dollars per person"),
    ], ignore_index=True)

    kpis = add_geo_columns(kpis)
    kpis = kpis[OUTPUT_COLUMNS].sort_values(["kpi", "geo", "ref_date"])
    kpis = kpis.reset_index(drop=True)

    os.makedirs(CLEAN_DIR, exist_ok=True)
    kpis.to_parquet(os.path.join(CLEAN_DIR, "kpis.parquet"), index=False)
    kpis.to_csv(os.path.join(CLEAN_DIR, "kpis.csv"), index=False)
    latest = latest_snapshot(kpis)
    latest.to_csv(os.path.join(CLEAN_DIR, "kpis_latest.csv"), index=False)

    print(f"\nSaved {len(kpis):,} KPI rows to "
          f"{os.path.relpath(CLEAN_DIR, PROJECT_DIR)}/kpis.parquet (+ .csv)")
    summary = (kpis.groupby(["kpi", "frequency"])
               .agg(regions=("geo", "nunique"), first=("ref_date", "min"),
                    last=("ref_date", "max"), rows=("value", "size")))
    print(summary.to_string())
    return kpis, latest


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build data/clean/kpis.* from StatCan tables")
    parser.add_argument("--force", action="store_true", help="re-download every source table")
    args = parser.parse_args(argv)
    build(force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
