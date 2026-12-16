# Canada Data

Download any Statistics Canada table, clean it, and build a KPI file for a dashboard.
A second dashboard does the same for the United States from FRED (see
[United States](#united-states)).

## Quick start

```bash
python build_kpis.py
```

It first asks StatCan when each source table was last released. If nothing is new since
the last build it stops there (about 3 seconds, no downloads). Otherwise it downloads only
the re-released tables (about 100 MB the first time) and writes:

| File | What's in it |
|---|---|
| `data/clean/kpis.parquet` / `kpis.csv` | Every KPI for every region and period, one row each |
| `data/clean/kpis_latest.csv` | Latest value per KPI, region and category, with the change from a year earlier |
| `data/clean/kpis_sources.json` | Release date of each source table used for the build |

Use `python build_kpis.py --force` to re-download everything regardless.

Needs `pandas`, `pyarrow` and `requests` only.

## KPIs

| `kpi` | Regions | Frequency | Source table |
|---|---|---|---|
| `gdp_real_monthly` | Canada | monthly | 36-10-0434-01 (all industries, chained 2017 $, seasonally adjusted at annual rates) |
| `gdp_nominal` | Canada + 13 provinces/territories | annual | 36-10-0222-01 (GDP at market prices, current $) |
| `gdp_real` | Canada + 13 | annual | 36-10-0222-01 (chained 2017 $) |
| `gdp_per_capita` | Canada + 13 | annual | nominal GDP ÷ July 1 population |
| `gdp_per_capita_real` | Canada + 13 | annual | real GDP ÷ July 1 population |
| `population` | Canada + 13 | quarterly | 17-10-0009-01 |
| `unemployment_rate` | Canada + 10 provinces | monthly | 14-10-0287-01 (15+, seasonally adjusted) |
| `employment` | Canada + 10 provinces | monthly | 14-10-0355-01 (seasonally adjusted); one row per industry in `category` (21 categories: 17 industries plus 4 totals) |
| `cpi` | Canada + 10 provinces | monthly | 18-10-0004-01 (all-items, 2002=100) |
| `inflation_rate` | Canada + 10 provinces | monthly | 12-month % change in `cpi` |
| `exports_12m` | Canada + 13 | monthly | 12-10-0175-01: goods exported to other countries (domestic exports + re-exports) over the latest 12 months |
| `imports_12m` | Canada + 13 | monthly | 12-10-0175-01: goods imported over the latest 12 months |
| `trade_balance_12m` | Canada + 13 | monthly | `exports_12m` − `imports_12m` |
| `exports_us_share` | Canada + 13 | monthly | % of `exports_12m` going to the United States |
| `partner_exports`, `partner_imports` | Canada | monthly | 12-10-0011-01 (balance of payments basis, seasonally adjusted); `category` = trading partner (9: all countries, US, EU, China, UK, Mexico, Japan, South Korea, India) |
| `interprovincial_exports`, `interprovincial_imports` | 13 provinces/territories | annual | 36-10-0697-01: goods and services sold to / bought from other provinces, current $ |
| `international_exports`, `international_imports` | 13 | annual | 36-10-0697-01: total exports/imports minus the interprovincial part (goods and services) |

The Labour Force Survey and the provincial CPI don't cover the territories.

Columns: `kpi, kpi_label, category, geo, geo_code, geo_level, ref_date, frequency, value, unit, source_pid`.
`category` is the industry for `employment` and empty for everything else.
`value` is always in real units (dollars, persons, percent), with StatCan's
"millions"/"thousands" scaling already applied.

## Any other table

```bash
python statcan_ingest.py --search "consumer price index"   # find a table ID
python statcan_ingest.py 18-10-0004-01                       # -> data/clean/18100004.parquet
```

```python
from statcan_ingest import ingest
df = ingest("18100004")                                   # cleaned DataFrame
df = ingest("14100287", filters={"GEO": ["Ontario"]})     # filter big tables while reading
```

Every cleaned table has `ref_date` (a date), `geo`, one snake_case column per table
dimension, `uom`, `value`, `status` and `vector`. To make a new table part of the KPI
file, add an entry to `KPI_SPECS` in `build_kpis.py`.

## Dashboard

```bash
streamlit run kpi_dashboard.py
```

The app has two pages, picked in the sidebar: **Canada** ([canada_dashboard.py](canada_dashboard.py))
and **United States** ([us_dashboard.py](us_dashboard.py)). The Canada page shows:

- Headline cards for any region: GDP, real growth, GDP per capita, population,
  unemployment and inflation, each with its change from a year earlier.
- **Map**: a bubble per province/territory coloured by unemployment, inflation, GDP per
  capita, real growth or population growth. Click a bubble to make it the headline region.
- **Industry share & growth**: one chart listing each industry once, with its share of
  all jobs on the left and its job growth over the past year on the right (green up,
  red down) for the headline region. For a province, thin grey bars show Canada.
- Tabs for a province comparison table, GDP, GDP per capita, unemployment, inflation
  (with the Bank of Canada 2% target and a 5-year running average for the headline
  region), employment by industry (jobs by industry and the
  biggest changes over the past year), population, and the raw data with CSV download.
- **Job market** (Ontario): job vacancies and the average offered hourly wage by occupation
  from the Job Vacancy and Wage Survey, which fields are forecast to have more or fewer
  openings over the next four quarters, each occupation's trend with its forecast and an 80%
  range, and how accurate the forecast has been (see [Job market tracker](#job-market-tracker)).
- **Trade**: goods trade with other countries for the headline region (12-month exports,
  imports, balance and the share sent to the US), every province's exports, imports and
  balance, Canada's biggest trading partners, and trade between provinces: how much of
  each province's sales go to the rest of Canada versus abroad.

**Light and dark mode:** the web page follows the device's setting and has a button to switch; the Streamlit app uses its own theme setting (⋮ menu → Settings), and its map is drawn in colours that suit both.

**Keep both versions together:** every change to a dashboard goes into both the Streamlit page and the web page, so they show the same things: `canada_dashboard.py` with `site_template/index.html`, and `us_dashboard.py` with `site_template/us.html`.

**Data refresh:** every 3 hours the dashboard asks StatCan whether any source table has
a new release and rebuilds the KPI file only if one has. **Check StatCan now** in the
sidebar does the same check immediately; the sidebar also lists each table's release date.

Needs `streamlit` and `plotly` as well.

## Job market tracker

```bash
python build_jobs.py                   # download only if StatCan released new data, then rebuild
python build_jobs.py --forecast-only   # redo the forecast from jobs.csv (no download)
```

Source: StatCan table 14-10-0444-01 (Job Vacancy and Wage Survey: job vacancies and average
offered hourly wage by occupation, quarterly, not seasonally adjusted, 2015 on, NOC 2021).
The survey skipped the second and third quarters of 2020.

| File (in `data/clean/`) | What's in it |
|---|---|
| `jobs.csv` | Ontario and Canada, every quarter: vacancies and offered wage for all occupations, the 10 broad occupational categories and the major groups |
| `jobs_forecast.csv` | Ontario vacancies for the next 4 quarters per occupation, with an 80% range |
| `jobs_outlook.csv` | Per occupation: vacancies over the past 4 quarters and the change from the 4 before, the forecast for the next 4 and its change, the latest wage and its change over a year |
| `jobs_accuracy.json` | How each forecasting model did on held-out quarters, and which one is used |
| `jobs_sources.json` | The table's release time |

**How the forecast is chosen.** Each candidate model forecasts 1 to 4 quarters ahead from
past quarters using only the data before them, and is scored against what StatCan later
published (WAPE: total miss as a % of actual vacancies, over the 10 broad categories). The
baseline is the same quarter last year. There are three test periods because the job market
behaved very differently in each: before the pandemic, the fall from the 2022 peak, and the
latest six quarters. A model replaces the baseline only if it beats it in all three; among
those, the one with the lowest average error is used. The 80% range comes from the chosen
model's own misses since 2020. The weekly refresh reruns all of this when StatCan publishes
a new quarter, so the choice can change.

## United States

```bash
python build_us_kpis.py
```

Downloads the US figures from [FRED](https://fred.stlouisfed.org/) (the St. Louis Fed's free
data service; no API key needed) and writes `data/clean/us_kpis.parquet` in the same layout
as the Canada file, plus `us_kpis_sources.json`. It's about a thousand series in batches of
12 (FRED's limit), so it takes 5-15 minutes; it rewrites the file only if a number changed.

| `kpi` | Regions | Frequency | FRED series |
|---|---|---|---|
| `gdp_nominal`, `gdp_real` | US + 50 states + DC | annual | `GDPA`, `GDPCA`; states `{ST}NGSP`, `{ST}RGSP` (BEA, from 1997) |
| `gdp_real_quarterly` | US | quarterly | `GDPC1` (seasonally adjusted annual rate) |
| `population` | US + 51 | annual | `{ST}POP` (Census, July 1); US = sum of the states and DC |
| `gdp_per_capita`, `gdp_per_capita_real` | US + 51 | annual | GDP ÷ population |
| `unemployment_rate` | US + 51 | monthly | `UNRATE`, `{ST}UR` (seasonally adjusted) |
| `employment` | US + 51 | monthly | `PAYEMS` and 11 supersectors (`USCONS`, `MANEMP`, ...); states `{ST}NA`, `{ST}CONS`, ... (or the BLS id `SMS{fips}00000{sector}00000001` where FRED has only that); `category` = industry |
| `cpi`, `inflation_rate` | US | monthly | `CPIAUCNS` (BLS publishes no state CPI) |
| `exports_12m`, `imports_12m`, `trade_balance_12m` | US + 51 | monthly | `EXPTOTUS`/`IMPTOTUS`, `EXPTOT{ST}`/`IMPTOT{ST}` (goods, Census), summed over 12 months |
| `partner_exports`, `partner_imports` | US | monthly | `EXPCA`, `IMPCA`, ...; `category` = partner (all countries, Canada, Mexico, China, EU, Japan, Germany, UK, South Korea, India) |

The US page has the same tabs as the Canada one (the Inflation tab shows the US monthly rate
with the same 5-year running average), with a state map (click a state to pick it)
and a "States compared" table. There's no interprovincial-style trade section: there's no
official data on trade between US states.

## Using the KPI file in your own Streamlit code

```python
import pandas as pd
import streamlit as st

@st.cache_data
def load_kpis():
    return pd.read_parquet("data/clean/kpis.parquet")

kpis = load_kpis()
latest = pd.read_csv("data/clean/kpis_latest.csv")

canada = latest[latest.geo == "Canada"].set_index("kpi")
st.metric("Unemployment rate", f"{canada.loc['unemployment_rate', 'value']:.1f}%",
          f"{canada.loc['unemployment_rate', 'change_year_ago']:+.1f} pts", delta_color="inverse")

per_capita = kpis[(kpis.kpi == "gdp_per_capita") & (kpis.geo_level != "country")]
st.line_chart(per_capita, x="ref_date", y="value", color="geo_code")
```

## Hosting online (Streamlit Community Cloud)

1. Sign in at https://share.streamlit.io with your GitHub account.
2. **Create app** → repo `MetricMarauder/canada-dashboard`, branch `main`, main file `kpi_dashboard.py`, Python 3.12.
3. Deploy. Packages come from `requirements.txt`; the dashboard starts from the committed `data/clean/kpis.parquet` and refreshes itself when StatCan publishes new data.

## Public web page (GitHub Pages)

Static copies of both dashboards are published by GitHub Pages from the `docs/` folder on `main`:

- Canada: https://metricmarauder.github.io/canada-dashboard/ (`site_template/index.html` → `docs/`)
- United States: https://metricmarauder.github.io/canada-dashboard/us/ (`site_template/us.html` → `docs/us/`)

Each page links to the other at the top and draws every chart in the browser with Plotly.js.

- `python export_site.py` writes both pages and their `data.json` files from the KPI files.
- `python export_site.py --publish` does that, commits `docs/` and pushes (run it on `main`).

The pages update themselves: the GitHub Actions workflow `.github/workflows/refresh-data.yml` runs every Monday at 08:00 UTC (3 am Toronto time in winter, 4 am in summer). It asks StatCan whether any source table has a new release (including the job vacancy table, rebuilt by `build_jobs.py`), downloads the latest US figures from FRED, and only if something changed rebuilds the pages and pushes them to `main`. A manual run can tick **jobs_only** to rebuild just the job market tracker; it runs on the branch it's started from.

Pull requests are checked by `.github/workflows/check.yml`: it reruns the job forecast, runs both Streamlit pages headless (`tests/smoke_app.py`) and opens the exported Canada page in a browser (`tests/web_page.mjs`). To run it now: GitHub → Actions → "Refresh StatCan data" → Run workflow.

To update by hand instead, on `main`: `python build_kpis.py && python build_us_kpis.py && python build_jobs.py && python export_site.py --publish`.

## First version and learning scripts

`first-version/` holds the project's first pipeline and dashboard (`pipeline.py`, `dashboard.py`, `config.py`, ...) and the learning scripts from the `learn/simple-statcan-v1` branch (`app.py`, `prepare.py`, `tableTracker.py`, `excel_viewer.py`). The current dashboard and web page don't use them. Run them from the repository root, e.g. `streamlit run first-version/app.py`, so they find `data/`.

## Data licence

Canada: contains information licensed under the [Open Government Licence – Canada](https://open.canada.ca/en/open-government-licence-canada). Source: Statistics Canada.

United States: U.S. Bureau of Economic Analysis, Bureau of Labor Statistics and Census Bureau figures (US government works, public domain), retrieved from FRED, Federal Reserve Bank of St. Louis.
