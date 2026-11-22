# Canada Data

Download any Statistics Canada table, clean it, and build a KPI file for a dashboard.

## Quick start

```bash
python build_kpis.py
```

This downloads the source tables (about 70 MB the first time; after that only tables
StatCan has re-released) and writes:

| File | What's in it |
|---|---|
| `data/clean/kpis.parquet` / `kpis.csv` | Every KPI for every region and period, one row each |
| `data/clean/kpis_latest.csv` | Latest value per KPI and region, with the change from a year earlier |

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
| `unemployment_rate` | Canada + 10 provinces | monthly | 14-10-0287-01 (15+, seasonally adjusted); the Labour Force Survey does not cover the territories |

Columns: `kpi, kpi_label, geo, geo_code, geo_level, ref_date, frequency, value, unit, source_pid`.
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

[kpi_dashboard.py](kpi_dashboard.py) shows headline cards for any region (GDP, real
growth, GDP per capita, population, unemployment, each with its change from a year
earlier), a province comparison table, and tabs for GDP, GDP per capita, unemployment,
population and the raw data (with CSV download). The sidebar picks the region, the
provinces to compare, the year range and nominal vs inflation-adjusted dollars.
**Refresh data from StatCan** rebuilds the KPI file in place.

Needs `streamlit` and `plotly` as well.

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
