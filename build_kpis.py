"""
Build one dashboard-ready KPI file from Statistics Canada tables.

    python build_kpis.py            # rebuild only if StatCan released new data
    python build_kpis.py --force    # re-download every source table and rebuild

Before doing any work it asks StatCan when each source table was last released.
If none has changed since the last build, it stops there (a few small requests,
no downloads). If some have, it downloads just those and rebuilds the KPI files.

Outputs (in data/clean/)
------------------------
kpis.parquet / kpis.csv   every KPI, every region, every period (long / tidy format)
kpis_latest.csv           one row per KPI x region x category: latest value and change vs a year earlier
kpis_sources.json         release time of each source table used for the last build

Columns in kpis.*:
    kpi          short id, e.g. gdp_nominal, unemployment_rate
    kpi_label    human-readable name for charts
    category     breakdown within a KPI (the industry, for employment); '' otherwise
    geo          Canada or a province / territory name
    geo_code     CA, ON, QC, ...
    geo_level    country / province / territory
    ref_date     start of the period
    frequency    monthly / quarterly / annual
    value        the number in real units (dollars, persons, percent, index)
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
employment            Employment by industry, monthly    14-10-0355-01  seasonally adjusted; category = industry
cpi                   Consumer Price Index, monthly      18-10-0004-01  all-items, 2002=100, not seasonally adjusted
inflation_rate        12-month % change in the CPI       derived
exports_12m           Exports to other countries, 12 months   12-10-0175-01  goods, customs basis (domestic exports + re-exports)
imports_12m           Imports from other countries, 12 months 12-10-0175-01  goods, customs basis
trade_balance_12m     exports_12m - imports_12m           derived
exports_us_share      % of 12-month exports going to the United States   derived
partner_exports       Canada's exports by trading partner  12-10-0011-01  balance of payments basis, seasonally adjusted, monthly; category = partner
partner_imports       Canada's imports by trading partner  12-10-0011-01  same
interprovincial_exports  Sales to other provinces, annual    36-10-0697-01  goods and services, current $
interprovincial_imports  Purchases from other provinces      36-10-0697-01  same
international_exports    Exports to other countries, annual  36-10-0697-01  total exports minus interprovincial exports
international_imports    Imports from other countries        36-10-0697-01  total imports minus interprovincial imports

The Labour Force Survey (unemployment, employment) and the provincial CPI do not
cover the territories.

To add a KPI: pick a table (python statcan_ingest.py --search "..."), look at its
columns, and add an entry to KPI_SPECS below.
"""

import argparse
import json
import os
import sys

import pandas as pd

from statcan_ingest import CLEAN_DIR, PROJECT_DIR, get_metadata_many, ingest, normalize_pid

KPI_PATH = os.path.join(CLEAN_DIR, "kpis.parquet")
SOURCES_PATH = os.path.join(CLEAN_DIR, "kpis_sources.json")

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

# Employment categories that are sums of other categories (useful totals, but
# leave them out when showing an industry mix so nothing is counted twice).
INDUSTRY_TOTALS = [
    "Total employed, all industries",
    "Goods-producing sector",
    "Services-producing sector",
    "Wholesale and retail trade",
]

# Each spec: which table, which rows (column -> value), and how to label the result.
# Column names here are the cleaned snake_case names from statcan_ingest.clean_table.
# "read_filters" (raw StatCan column names) filter big tables while reading them.
# "category_col" keeps one column as a breakdown (e.g. industry) instead of fixing it.
KPI_SPECS = [
    {
        "kpi": "hourly_wage", "pid": "14100063", "frequency": "monthly",
        "kpi_label": "Average hourly wage, employees aged 15+, unadjusted",
        "unit": "current dollars per hour", "where": {},
        "read_filters": {
            "Wages": "Average hourly wage rate",
            "Type of work": "Both full- and part-time employees",
            "North American Industry Classification System (NAICS)": "Total employees, all industries",
            "Gender": "Total - Gender", "Age group": "15 years and over",
        },
    },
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
        "read_filters": {
            "Labour force characteristics": ["Unemployment rate"],
            "Gender": ["Total - Gender"],
            "Age group": ["15 years and over"],
            "Statistics": ["Estimate"],
            "Data type": ["Seasonally adjusted"],
        },
    },
    {
        "kpi": "employment",
        "kpi_label": "Employment",
        "pid": "14100355",
        "frequency": "monthly",
        "unit": "persons",
        "category_col": "north_american_industry_classification_system_naics",
        "where": {
            "statistics": "Estimate",
            "data_type": "Seasonally adjusted",
        },
        "read_filters": {
            "Statistics": ["Estimate"],
            "Data type": ["Seasonally adjusted"],
        },
    },
    {
        "kpi": "cpi",
        "kpi_label": "Consumer Price Index (2002=100)",
        "pid": "18100004",
        "frequency": "monthly",
        "unit": "index, 2002=100",
        "where": {"products_and_product_groups": "All-items"},
        "read_filters": {"Products and product groups": ["All-items", "Shelter"]},
    },
    {
        "kpi": "shelter_cpi", "kpi_label": "Shelter price index",
        "pid": "18100004", "frequency": "monthly", "unit": "index, 2002=100",
        "where": {"products_and_product_groups": "Shelter"},
        "read_filters": {"Products and product groups": ["All-items", "Shelter"]},
    },
    # Trade. KPIs whose name starts with "_" are building blocks for the derived
    # trade KPIs below and are dropped before saving.
    {
        "kpi": "_trade_all",
        "kpi_label": "Merchandise trade with all countries, monthly",
        "pid": "12100175",
        "frequency": "monthly",
        "unit": "dollars",
        "category_col": "trade",   # Import / Domestic export / Re-export
        "where": {
            "north_american_product_classification_system_napcs": "Total of all merchandise",
            "principal_trading_partners": "All countries",
        },
        "read_filters": {
            "North American Product Classification System (NAPCS)": ["Total of all merchandise"],
            "Principal trading partners": ["All countries", "United States"],
        },
    },
    {
        "kpi": "_trade_us",
        "kpi_label": "Merchandise trade with the United States, monthly",
        "pid": "12100175",
        "frequency": "monthly",
        "unit": "dollars",
        "category_col": "trade",
        "where": {
            "north_american_product_classification_system_napcs": "Total of all merchandise",
            "principal_trading_partners": "United States",
        },
        "read_filters": {
            "North American Product Classification System (NAPCS)": ["Total of all merchandise"],
            "Principal trading partners": ["All countries", "United States"],
        },
    },
    {
        "kpi": "partner_exports",
        "kpi_label": "Exports by trading partner (Canada, monthly)",
        "pid": "12100011",
        "frequency": "monthly",
        "unit": "dollars",
        "category_col": "principal_trading_partners",
        "where": {"trade": "Export", "basis": "Balance of payments",
                  "seasonal_adjustment": "Seasonally adjusted"},
    },
    {
        "kpi": "partner_imports",
        "kpi_label": "Imports by trading partner (Canada, monthly)",
        "pid": "12100011",
        "frequency": "monthly",
        "unit": "dollars",
        "category_col": "principal_trading_partners",
        "where": {"trade": "Import", "basis": "Balance of payments",
                  "seasonal_adjustment": "Seasonally adjusted"},
    },
    {
        "kpi": "_interprovincial",
        "kpi_label": "Interprovincial and international trade, annual",
        "pid": "36100697",
        "frequency": "annual",
        "unit": "dollars",
        "category_col": "estimates",
        "where": {"prices": "Current Prices"},
    },
]

# Trading partners kept for the partner charts (the table has 28).
TRADE_PARTNERS = ["All countries", "United States", "European Union", "China", "United Kingdom",
                  "Mexico", "Japan", "South Korea", "India"]

OUTPUT_COLUMNS = ["kpi", "kpi_label", "category", "geo", "geo_code", "geo_level",
                  "ref_date", "frequency", "value", "unit", "source_pid"]


# ────────────────────────────────────────────────────────────────
# Turning cleaned tables into KPI rows
# ────────────────────────────────────────────────────────────────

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
    category_col = spec.get("category_col")
    # Drop trailing classification codes: "Retail trade [44-45]" -> "Retail trade".
    out["category"] = (rows[category_col].str.replace(r"\s*\[[^\]]*\]$", "", regex=True)
                       if category_col else "")

    # A KPI must have exactly one number per region, period and category.
    duplicates = out.duplicated(["geo", "ref_date", "category"]).sum()
    if duplicates:
        raise ValueError(f"{spec['kpi']}: {duplicates} duplicate rows; "
                         f"add more conditions to 'where'")
    out["kpi"] = spec["kpi"]
    out["kpi_label"] = spec["kpi_label"]
    out["frequency"] = spec["frequency"]
    out["unit"] = spec["unit"]
    out["source_pid"] = spec["pid"]
    return out


def derived(rows, kpi, label, frequency, unit):
    rows = rows.copy()
    rows["kpi"] = kpi
    rows["kpi_label"] = label
    rows["category"] = ""
    rows["frequency"] = frequency
    rows["unit"] = unit
    rows["source_pid"] = "derived"
    return rows


def per_capita(kpis, gdp_kpi, new_kpi, label, unit):
    """Annual GDP divided by the July 1 population of the same year and region."""
    gdp = kpis[kpis["kpi"] == gdp_kpi][["geo", "ref_date", "value"]]
    pop = kpis[(kpis["kpi"] == "population") & (kpis["ref_date"].dt.month == 7)]
    pop = pop.assign(ref_date=pop["ref_date"].dt.to_period("Y").dt.to_timestamp())
    merged = gdp.merge(pop[["geo", "ref_date", "value"]],
                       on=["geo", "ref_date"], suffixes=("_gdp", "_pop"))
    out = merged[["geo", "ref_date"]].copy()
    out["value"] = merged["value_gdp"] / merged["value_pop"]
    return derived(out, new_kpi, label, "annual", unit)


def inflation(kpis):
    """Inflation rate = % change in the CPI from the same month a year earlier."""
    cpi = kpis[kpis["kpi"] == "cpi"][["geo", "ref_date", "value"]]
    year_ago = cpi.assign(ref_date=cpi["ref_date"] + pd.DateOffset(years=1))
    merged = cpi.merge(year_ago, on=["geo", "ref_date"], suffixes=("", "_year_ago"))
    out = merged[["geo", "ref_date"]].copy()
    out["value"] = (merged["value"] / merged["value_year_ago"] - 1) * 100
    return derived(out, "inflation_rate", "Inflation rate (CPI, 12-month change)",
                   "monthly", "percent")


def rolling_12_months(rows):
    """Sum of the latest 12 months per region; a month is left out unless all 12 are there."""
    out = []
    for geo, g in rows.groupby("geo"):
        monthly = g.set_index("ref_date")["value"].sort_index().asfreq("MS")
        total = monthly.rolling(12, min_periods=12).sum().dropna()
        out.append(pd.DataFrame({"geo": geo, "ref_date": total.index, "value": total.values}))
    return pd.concat(out, ignore_index=True)


def trade(kpis):
    """
    Goods trade with other countries by province (12-month totals, since the monthly
    figures aren't seasonally adjusted), and trade between provinces.
    """
    def flows(kpi):
        rows = kpis[kpis["kpi"] == kpi]
        wide = rows.pivot_table(index=["geo", "ref_date"], columns="category", values="value")
        exports = (wide["Domestic export"] + wide["Re-export"].fillna(0)).rename("value").reset_index()
        imports = wide["Import"].rename("value").reset_index()
        return rolling_12_months(exports.dropna()), rolling_12_months(imports.dropna())

    exports, imports = flows("_trade_all")
    us_exports, _ = flows("_trade_us")
    balance = exports.merge(imports, on=["geo", "ref_date"], suffixes=("_x", "_m"))
    balance = balance.assign(value=balance["value_x"] - balance["value_m"])[["geo", "ref_date", "value"]]
    share = exports.merge(us_exports, on=["geo", "ref_date"], suffixes=("", "_us"))
    share = share.assign(value=share["value_us"] / share["value"] * 100)[["geo", "ref_date", "value"]]

    flows_12m = [
        derived(exports, "exports_12m", "Exports to other countries (goods, last 12 months)",
                "monthly", "dollars"),
        derived(imports, "imports_12m", "Imports from other countries (goods, last 12 months)",
                "monthly", "dollars"),
        derived(balance, "trade_balance_12m", "Trade balance with other countries (goods, last 12 months)",
                "monthly", "dollars"),
        derived(share, "exports_us_share", "Share of exports going to the United States (last 12 months)",
                "monthly", "percent"),
    ]
    for part in flows_12m:
        part["source_pid"] = "12100175"

    ip = kpis[kpis["kpi"] == "_interprovincial"].pivot_table(
        index=["geo", "ref_date"], columns="category", values="value")
    between = {
        "interprovincial_exports": ("Sales to other provinces and territories (goods and services)",
                                    ip["Interprovincial exports"]),
        "interprovincial_imports": ("Purchases from other provinces and territories (goods and services)",
                                    ip["Interprovincial imports"]),
        "international_exports": ("Exports to other countries (goods and services)",
                                  ip["Total exports"] - ip["Interprovincial exports"]),
        "international_imports": ("Imports from other countries (goods and services)",
                                  ip["Total imports"] - ip["Interprovincial imports"]),
    }
    annual = []
    for kpi, (label, values) in between.items():
        part = derived(values.rename("value").dropna().reset_index(), kpi, label, "annual", "dollars")
        part["source_pid"] = "36100697"
        annual.append(part)
    return pd.concat(flows_12m + annual, ignore_index=True)


def add_geo_columns(kpis):
    # Keep current provinces/territories only (drops e.g. 'Outside Canada', the
    # pre-1999 'Northwest Territories including Nunavut', and CPI city series).
    kpis = kpis[kpis["geo"].isin(GEO_CODES)].copy()
    kpis["geo_code"] = kpis["geo"].map(lambda g: GEO_CODES[g][0])
    kpis["geo_level"] = kpis["geo"].map(lambda g: GEO_CODES[g][1])
    return kpis


def latest_snapshot(kpis):
    """Latest value per KPI x region x category, plus the value a year earlier."""
    keys = ["kpi", "geo", "category"]
    kpis = kpis.sort_values("ref_date")
    latest = kpis.groupby(keys, as_index=False).tail(1).copy()
    year_ago = kpis[keys + ["ref_date", "value"]].copy()
    year_ago["ref_date"] = year_ago["ref_date"] + pd.DateOffset(years=1)
    latest = latest.merge(year_ago.rename(columns={"value": "value_year_ago"}),
                          on=keys + ["ref_date"], how="left")
    rate_like = latest["unit"] == "percent"
    latest["change_year_ago"] = latest["value"] - latest["value_year_ago"]
    latest["pct_change_year_ago"] = (latest["value"] / latest["value_year_ago"] - 1) * 100
    # For a rate, "% change" is misleading; report the percentage-point change instead.
    latest.loc[rate_like, "pct_change_year_ago"] = float("nan")
    return latest.sort_values(["kpi", "geo_level", "geo", "category"]).reset_index(drop=True)


# ────────────────────────────────────────────────────────────────
# Only rebuild when StatCan has released something new
# ────────────────────────────────────────────────────────────────

def source_pids():
    return sorted({normalize_pid(spec["pid"]) for spec in KPI_SPECS})


def load_sources():
    """Release times recorded at the last build ({} if there hasn't been one)."""
    if not os.path.exists(SOURCES_PATH):
        return {}
    with open(SOURCES_PATH, encoding="utf-8") as f:
        return json.load(f)


def check_releases():
    """
    Ask StatCan for the current release time of every source table.
    Returns (metadata by pid, list of pids released since the last build).
    """
    previous = load_sources()
    metadata = get_metadata_many(source_pids())   # one request for every table
    changed = [pid for pid, meta in metadata.items()
               if previous.get(pid, {}).get("release_time") != meta["releaseTime"]]
    return metadata, changed


def build(force=False):
    """
    Rebuild the KPI files if any source table has a new release (or `force`).
    Returns a dict: rebuilt (bool), changed (list of pids), checked_at (timestamp).
    """
    metadata, changed = check_releases()
    checked_at = pd.Timestamp.now().isoformat(timespec="seconds")
    if not force and not changed and os.path.exists(KPI_PATH):
        print("All source tables are unchanged since the last build; nothing to do.")
        return {"rebuilt": False, "changed": [], "checked_at": checked_at}

    if changed:
        for pid in changed:
            print(f"New release: {pid} {metadata[pid]['cubeTitleEn']} "
                  f"({metadata[pid]['releaseTime']})")

    tables = {}
    parts = []
    for spec in KPI_SPECS:
        pid = normalize_pid(spec["pid"])
        filters = spec.get("read_filters")
        key = (pid, repr(sorted((filters or {}).items())))   # reuse a table across KPIs
        if key not in tables:
            tables[key] = ingest(pid, filters=filters, force=force, meta=metadata[pid])
        parts.append(extract_kpi(spec, tables[key]))

    kpis = pd.concat(parts, ignore_index=True)
    kpis = pd.concat([
        kpis,
        per_capita(kpis, "gdp_nominal", "gdp_per_capita",
                   "GDP per capita (current dollars)", "dollars per person"),
        per_capita(kpis, "gdp_real", "gdp_per_capita_real",
                   "Real GDP per capita (chained 2017 dollars)",
                   "chained 2017 dollars per person"),
        inflation(kpis),
        trade(kpis),
    ], ignore_index=True)
    kpis = kpis[~kpis["kpi"].str.startswith("_")]
    partners = kpis["kpi"].isin(["partner_exports", "partner_imports"])
    kpis = kpis[~partners | kpis["category"].isin(TRADE_PARTNERS)]

    kpis = add_geo_columns(kpis)
    kpis = kpis[OUTPUT_COLUMNS].sort_values(["kpi", "geo", "category", "ref_date"])
    kpis = kpis.reset_index(drop=True)

    os.makedirs(CLEAN_DIR, exist_ok=True)
    kpis.to_parquet(KPI_PATH, index=False)
    kpis.to_csv(os.path.join(CLEAN_DIR, "kpis.csv"), index=False)
    latest_snapshot(kpis).to_csv(os.path.join(CLEAN_DIR, "kpis_latest.csv"), index=False)

    # Record what we built from, so the next run can tell whether anything changed.
    sources = {pid: {"title": meta["cubeTitleEn"], "release_time": meta["releaseTime"]}
               for pid, meta in metadata.items()}
    with open(SOURCES_PATH, "w", encoding="utf-8") as f:
        json.dump(sources, f, indent=2)

    print(f"\nSaved {len(kpis):,} KPI rows to "
          f"{os.path.relpath(CLEAN_DIR, PROJECT_DIR)}/kpis.parquet (+ .csv)")
    summary = (kpis.groupby(["kpi", "frequency"])
               .agg(regions=("geo", "nunique"), categories=("category", "nunique"),
                    first=("ref_date", "min"), last=("ref_date", "max"),
                    rows=("value", "size")))
    print(summary.to_string())
    return {"rebuilt": True, "changed": changed, "checked_at": checked_at}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build data/clean/kpis.* from StatCan tables")
    parser.add_argument("--force", action="store_true",
                        help="re-download every source table and rebuild")
    args = parser.parse_args(argv)
    build(force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
