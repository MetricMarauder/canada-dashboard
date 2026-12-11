"""
Build the United States KPI file (the same layout as build_kpis.py's Canada file) from FRED,
the St. Louis Fed's free data service. FRED's CSV download needs no API key.

    python build_us_kpis.py

FRED republishes figures from the BEA, BLS and Census Bureau. Every run downloads the
latest numbers (about a hundred small requests, a minute or two) and rewrites the KPI file
only if something changed.

Outputs (in data/clean/)
------------------------
us_kpis.parquet         every KPI, every region, every period (same columns as kpis.parquet)
us_kpis_sources.json    each KPI's FRED series and its latest period, plus a checksum of the
                        data, so the weekly refresh can tell when anything changed

KPIs and their FRED series ({ST} = a state's two-letter code, e.g. CA, TX)
------------------------------------------------------------------------
gdp_nominal          GDP, annual, current $             GDPA (US), {ST}NGSP (states, BEA)
gdp_real             Real GDP, chained 2017 $           GDPCA (US), {ST}RGSP (states)
gdp_real_quarterly   Real GDP, quarterly, annualized    GDPC1 (US only)
population           Resident population, July 1        {ST}POP (Census); US = sum of 50 states + DC
gdp_per_capita       nominal GDP / population           derived
gdp_per_capita_real  real GDP / population              derived
unemployment_rate    Unemployment rate, seasonally adj.  UNRATE (US), {ST}UR (states, BLS)
employment           Jobs by industry (payroll survey)  PAYEMS, USCONS, ... (US), {ST}NA, {ST}CONS, ... (states)
cpi                  CPI, all items, not seasonally adj. CPIAUCNS (US only; BLS has no state CPI)
inflation_rate       12-month % change in the CPI       derived
exports_12m          Goods exports, last 12 months      EXPTOTUS (US), EXPTOT{ST} (states, Census)
imports_12m          Goods imports, last 12 months      IMPTOTUS, IMPTOT{ST}
trade_balance_12m    exports_12m - imports_12m          derived
partner_exports      US goods exports by partner, monthly  EXPCA, EXPMX, EXPCH, ... (Census)
partner_imports      US goods imports by partner, monthly  IMPCA, IMPMX, IMPCH, ...
"""

import hashlib
import io
import json
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
CLEAN_DIR = os.path.join(PROJECT_DIR, "data", "clean")
KPI_PATH = os.path.join(CLEAN_DIR, "us_kpis.parquet")
SOURCES_PATH = os.path.join(CLEAN_DIR, "us_kpis_sources.json")
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
MAX_PER_REQUEST = 12   # FRED quietly drops any series past the 12th in one request
US = "United States"

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}

# State FIPS codes, for the BLS series ids FRED uses for state jobs by industry.
FIPS = dict(zip(STATES, ["01", "02", "04", "05", "06", "08", "09", "10", "11", "12", "13", "15", "16",
                         "17", "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "28", "29",
                         "30", "31", "32", "33", "34", "35", "36", "37", "38", "39", "40", "41", "42",
                         "44", "45", "46", "47", "48", "49", "50", "51", "53", "54", "55", "56"]))

ALL_JOBS = "Total nonfarm"
# Industry: (US series, state suffix, BLS supersector code). The 11 supersectors add up to
# total nonfarm jobs. A state's series is {ST}{suffix} (e.g. TXCONS); where FRED doesn't have
# that name it may still have the BLS id SMS{fips}00000{supersector}00000001 (e.g. California's
# information jobs). Small states publish mining, logging and construction as one number.
INDUSTRIES = {
    ALL_JOBS: ("PAYEMS", "NA", "00"),
    "Mining and logging": ("USMINE", "NRMN", "10"),
    "Construction": ("USCONS", "CONS", "20"),
    "Manufacturing": ("MANEMP", "MFG", "30"),
    "Trade, transportation, and utilities": ("USTPU", "TRAD", "40"),
    "Information": ("USINFO", "INFO", "50"),
    "Financial activities": ("USFIRE", "FIRE", "55"),
    "Professional and business services": ("USPBS", "PBSV", "60"),
    "Education and health services": ("USEHS", "EDUH", "65"),
    "Leisure and hospitality": ("USLAH", "LEIH", "70"),
    "Other services": ("USSERV", "SRVO", "80"),
    "Government": ("USGOVT", "GOVT", "90"),
}


def bls_jobs_id(st, supersector):
    return f"SMS{FIPS[st]}00000{supersector}00000001"

# Trading partner: FRED code used in EXP{code} / IMP{code}.
PARTNERS = {
    "All countries": "TOTUS", "Canada": "CA", "Mexico": "MX", "China": "CH",
    "European Union": "0003", "Japan": "JP", "Germany": "GE", "United Kingdom": "UK",
    "South Korea": "KR", "India": "5330",
}

LABELS = {
    "gdp_nominal": ("GDP (current dollars)", "dollars", "annual"),
    "gdp_real": ("Real GDP (chained 2017 dollars)", "chained 2017 dollars", "annual"),
    "gdp_real_quarterly": ("Real GDP, quarterly (United States)", "chained 2017 dollars, annualized",
                           "quarterly"),
    "population": ("Population (July 1)", "persons", "annual"),
    "gdp_per_capita": ("GDP per capita (current dollars)", "dollars per person", "annual"),
    "gdp_per_capita_real": ("Real GDP per capita (chained 2017 dollars)",
                            "chained 2017 dollars per person", "annual"),
    "unemployment_rate": ("Unemployment rate", "percent", "monthly"),
    "employment": ("Jobs (nonfarm payrolls)", "jobs", "monthly"),
    "cpi": ("Consumer Price Index (1982-84=100)", "index, 1982-84=100", "monthly"),
    "inflation_rate": ("Inflation rate (CPI, 12-month change)", "percent", "monthly"),
    "exports_12m": ("Goods exports to other countries (last 12 months)", "dollars", "monthly"),
    "imports_12m": ("Goods imports from other countries (last 12 months)", "dollars", "monthly"),
    "trade_balance_12m": ("Goods trade balance (last 12 months)", "dollars", "monthly"),
    "partner_exports": ("US goods exports by trading partner, monthly", "dollars", "monthly"),
    "partner_imports": ("US goods imports by trading partner, monthly", "dollars", "monthly"),
}

SOURCES = {
    "gdp_nominal": ("GDPA, {ST}NGSP", "GDP by state, current dollars (BEA)"),
    "gdp_real": ("GDPCA, {ST}RGSP", "Real GDP by state, chained 2017 dollars (BEA)"),
    "gdp_real_quarterly": ("GDPC1", "Real GDP, quarterly, seasonally adjusted annual rate (BEA)"),
    "population": ("{ST}POP", "Resident population by state (Census Bureau)"),
    "unemployment_rate": ("UNRATE, {ST}UR", "Unemployment rate, seasonally adjusted (BLS)"),
    "employment": ("PAYEMS, {ST}NA, {ST}CONS, ...", "Jobs by industry, nonfarm payrolls, seasonally adjusted (BLS)"),
    "inflation_rate": ("CPIAUCNS", "Consumer Price Index, all items, US city average (BLS)"),
    "exports_12m": ("EXPTOTUS, EXPTOT{ST}", "Goods exports by state of origin (Census Bureau)"),
    "imports_12m": ("IMPTOTUS, IMPTOT{ST}", "Goods imports by state (Census Bureau)"),
    "partner_exports": ("EXPCA, EXPMX, ...", "Goods exports and imports by trading partner (Census Bureau)"),
}


# ── Download ────────────────────────────────────────────────────────────────

def parse_csvs(content):
    """FRED sends one CSV, or a zip of one CSV per frequency when the series' frequencies differ."""
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            frames = [pd.read_csv(z.open(n)) for n in z.namelist() if n.endswith(".csv")]
    else:
        frames = [pd.read_csv(io.BytesIO(content))]
    out = {}
    for frame in frames:
        frame = frame.rename(columns={frame.columns[0]: "date"})
        frame["date"] = pd.to_datetime(frame["date"])
        for col in frame.columns[1:]:
            values = pd.to_numeric(frame[col], errors="coerce")   # FRED marks gaps with "."
            out[col] = pd.Series(values.values, index=frame["date"]).dropna()
    return out


def fetch(ids, attempts=4):
    """Download several FRED series at once: {series id: Series indexed by date}.

    One unknown id makes FRED reject the whole request, so on a 404 the ids are split in
    half and tried again, until the unknown ones are found and skipped.
    """
    for attempt in range(attempts):
        try:
            r = requests.get(FRED_CSV, params={"id": ",".join(ids)}, timeout=120)
            if r.status_code == 404:
                if len(ids) == 1:
                    return {}
                half = len(ids) // 2
                return fetch(ids[:half], attempts) | fetch(ids[half:], attempts)
            r.raise_for_status()
            return parse_csvs(r.content)
        except (requests.RequestException, ValueError):
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt * 3)


def download():
    """Every series this file needs, as {series id: Series}."""
    groups = [
        ["GDPA", "GDPCA"], ["GDPC1"], ["CPIAUCNS"], ["UNRATE"],
        [us for us, _, _ in INDUSTRIES.values()],
        [f"EXP{c}" for c in PARTNERS.values()], [f"IMP{c}" for c in PARTNERS.values()],
    ]
    for st in STATES:
        groups.append([f"{st}NGSP", f"{st}RGSP", f"{st}POP"])                      # annual
        monthly = ([f"{st}UR", f"EXPTOT{st}", f"IMPTOT{st}"]
                   + [f"{st}{suffix}" for _, suffix, _ in INDUSTRIES.values()])
        groups += [monthly[:MAX_PER_REQUEST], monthly[MAX_PER_REQUEST:]]
    assert all(len(g) <= MAX_PER_REQUEST for g in groups)
    data = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for result in pool.map(fetch, groups):
            data |= result

    # Jobs series missing under the short name: try the BLS id, one at a time (most don't exist).
    fallbacks = {f"{st}{suffix}": bls_jobs_id(st, code) for st in STATES
                 for _, suffix, code in INDUSTRIES.values() if f"{st}{suffix}" not in data}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name, result in zip(fallbacks, pool.map(fetch, [[i] for i in fallbacks.values()])):
            if result:
                data[name] = next(iter(result.values()))
    # Delaware, DC and Hawaii publish mining, logging and construction only as one number
    # (BLS supersector 15); count it as construction, as the page's caption says.
    for st in STATES:
        if f"{st}CONS" not in data:
            result = fetch([bls_jobs_id(st, "15")])
            if result:
                data[f"{st}CONS"] = next(iter(result.values()))
    missing = sorted(i for g in groups for i in g if i not in data)
    print(f"Downloaded {len(data)} FRED series. Not published (mostly mining in small states): "
          f"{', '.join(missing) or 'none'}")
    return data


# ── KPIs ────────────────────────────────────────────────────────────────────

def rows(kpi, geo, values, category="", scale=1.0):
    if values is None or values.empty:
        return pd.DataFrame()
    return pd.DataFrame({"kpi": kpi, "category": category, "geo": geo, "ref_date": values.index,
                         "value": values.values * scale})


def rolling_12(values):
    """Sum of each month and the 11 before it (only where all 12 months exist)."""
    values = values.asfreq("MS")
    return values.rolling(12, min_periods=12).sum().dropna()


def build_frame(data):
    get = data.get
    parts = [
        rows("gdp_nominal", US, get("GDPA"), scale=1e9),
        rows("gdp_real", US, get("GDPCA"), scale=1e9),
        rows("gdp_real_quarterly", US, get("GDPC1"), scale=1e9),
        rows("unemployment_rate", US, get("UNRATE")),
        rows("cpi", US, get("CPIAUCNS")),
    ]
    for name, (us_id, _, _) in INDUSTRIES.items():
        parts.append(rows("employment", US, get(us_id), name, 1e3))
    for name, code in PARTNERS.items():
        parts.append(rows("partner_exports", US, get(f"EXP{code}"), name, 1e6))
        parts.append(rows("partner_imports", US, get(f"IMP{code}"), name, 1e6))

    trade = {US: (get("EXPTOTUS"), get("IMPTOTUS"))}
    for st, name in STATES.items():
        parts += [rows("gdp_nominal", name, get(f"{st}NGSP"), scale=1e6),
                  rows("gdp_real", name, get(f"{st}RGSP"), scale=1e6),
                  rows("population", name, get(f"{st}POP"), scale=1e3),
                  rows("unemployment_rate", name, get(f"{st}UR"))]
        for industry, (_, suffix, _) in INDUSTRIES.items():
            parts.append(rows("employment", name, get(f"{st}{suffix}"), industry, 1e3))
        trade[name] = (get(f"EXPTOT{st}"), get(f"IMPTOT{st}"))

    for geo, (exports, imports) in trade.items():
        if exports is None or imports is None:
            continue
        ex, im = rolling_12(exports), rolling_12(imports)
        parts += [rows("exports_12m", geo, ex, scale=1e6), rows("imports_12m", geo, im, scale=1e6),
                  rows("trade_balance_12m", geo, (ex - im).dropna(), scale=1e6)]

    kpis = pd.concat([p for p in parts if not p.empty], ignore_index=True)

    # US population: the sum of the 50 states and DC, for years where every one is published.
    pop = kpis[kpis["kpi"] == "population"]
    counts = pop.groupby("ref_date")["geo"].nunique()
    full = counts[counts == len(STATES)].index
    us_pop = pop[pop["ref_date"].isin(full)].groupby("ref_date")["value"].sum()
    kpis = pd.concat([kpis, rows("population", US, us_pop)], ignore_index=True)

    # GDP per person, and inflation from the CPI.
    pop = kpis[kpis["kpi"] == "population"].set_index(["geo", "ref_date"])["value"]
    for gdp, per_capita in (("gdp_nominal", "gdp_per_capita"), ("gdp_real", "gdp_per_capita_real")):
        g = kpis[kpis["kpi"] == gdp].set_index(["geo", "ref_date"])["value"]
        pc = (g / pop).dropna()
        kpis = pd.concat([kpis, pd.DataFrame({"kpi": per_capita, "category": "",
                                              "geo": pc.index.get_level_values(0),
                                              "ref_date": pc.index.get_level_values(1),
                                              "value": pc.values})], ignore_index=True)
    cpi = get("CPIAUCNS")
    inflation = (cpi / cpi.shift(12, freq="MS") - 1).dropna() * 100
    kpis = pd.concat([kpis, rows("inflation_rate", US, inflation.reindex(cpi.index).dropna())],
                     ignore_index=True)

    codes = {name: st for st, name in STATES.items()} | {US: "US"}
    kpis["geo_code"] = kpis["geo"].map(codes)
    kpis["geo_level"] = kpis["geo"].map(lambda g: "country" if g == US
                                        else "district" if g == "District of Columbia" else "state")
    kpis["kpi_label"] = kpis["kpi"].map(lambda k: LABELS[k][0])
    kpis["unit"] = kpis["kpi"].map(lambda k: LABELS[k][1])
    kpis["frequency"] = kpis["kpi"].map(lambda k: LABELS[k][2])
    kpis["source_pid"] = "FRED"
    kpis["ref_date"] = pd.to_datetime(kpis["ref_date"])
    columns = ["kpi", "kpi_label", "category", "geo", "geo_code", "geo_level", "ref_date",
               "frequency", "value", "unit", "source_pid"]
    return kpis[columns].sort_values(["kpi", "category", "geo", "ref_date"]).reset_index(drop=True)


def sources_for(kpis):
    checksum = hashlib.sha256(pd.util.hash_pandas_object(kpis, index=False).values.tobytes()).hexdigest()
    latest = kpis.groupby("kpi")["ref_date"].max()
    out = {}
    for kpi, (series, title) in SOURCES.items():
        if kpi in latest:
            freq = LABELS[kpi][2]
            date = latest[kpi]
            out[series] = {"title": title,
                           "release_time": f"{date:%Y}" if freq == "annual"
                           else f"{date.year} Q{(date.month - 1) // 3 + 1}" if freq == "quarterly"
                           else f"{date:%B %Y}"}
    return {"series": out, "checksum": checksum}


def build():
    kpis = build_frame(download())
    # A failed download shouldn't replace good data: every state must have its main series.
    for kpi, category in (("gdp_nominal", ""), ("population", ""), ("unemployment_rate", ""),
                          ("employment", ALL_JOBS), ("exports_12m", "")):
        have = set(kpis.loc[(kpis["kpi"] == kpi) & (kpis["category"] == category), "geo"])
        missing = [s for s in [US, *STATES.values()] if s not in have]
        if missing:
            raise SystemExit(f"FRED returned no {kpi} {category} for {missing}; keeping the previous file.")
    sources = sources_for(kpis)
    old = None
    if os.path.exists(SOURCES_PATH):
        with open(SOURCES_PATH, encoding="utf-8") as f:
            old = json.load(f)
    if old and old.get("checksum") == sources["checksum"] and os.path.exists(KPI_PATH):
        print("No new US data since the last build.")
        return False
    os.makedirs(CLEAN_DIR, exist_ok=True)
    kpis.to_parquet(KPI_PATH, index=False)
    with open(SOURCES_PATH, "w", encoding="utf-8") as f:
        json.dump(sources, f, indent=2)
    print(f"Wrote {KPI_PATH}: {len(kpis):,} rows, {kpis['kpi'].nunique()} KPIs, "
          f"{kpis['geo'].nunique()} regions")
    return True


if __name__ == "__main__":
    build()
