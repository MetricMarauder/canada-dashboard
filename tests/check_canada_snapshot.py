"""Run with python tests/check_canada_snapshot.py after exporting the Canadian page."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

root = Path(__file__).resolve().parents[1]
clean = root / "data/clean"
docs = root / "docs"
data = json.loads((docs / "data.json").read_text())
overview = json.loads((docs / "overview.json").read_text())
assert data["sources"] == json.loads((clean / "kpis_sources.json").read_text())
for field in ("built", "sources", "regions", "kpis", "industries"):
    assert overview[field] == data[field], field
metrics = {"gdp_nominal", "gdp_real", "population", "unemployment_rate", "inflation_rate",
           "gdp_per_capita", "gdp_per_capita_real", "gdp_real_monthly", "shelter_cpi", "hourly_wage"}
assert overview["series"] == {key: v for key, v in data["series"].items()
                              if key.split("|")[0] in metrics}

frame = pd.read_parquet(clean / "kpis.parquet")
source = frame[frame.kpi != "cpi"]
groups = source.groupby(["kpi", "category", "geo"])
assert len(groups) == len(data["series"])
for fields, rows in groups:
    key = "|".join(fields)
    series = data["series"][key]
    freq = {"A": "YS", "M": "MS", "Q": "QS"}[series["f"]]
    dates = pd.date_range(series["s"], periods=len(series["v"]), freq=freq)
    actual = pd.Series(series["v"], index=dates, dtype=float).dropna()
    expected = rows.set_index("ref_date").value.sort_index().dropna()
    assert actual.index.equals(expected.index), key
    # The static exporter stores six significant figures.
    np.testing.assert_allclose(actual, expected, rtol=5e-6, atol=0, err_msg=key)

def values(metric):
    return frame[frame.kpi == metric].set_index(["geo", "ref_date"]).value.sort_index()

def compare(metric, expected):
    actual = values(metric)
    expected = expected.reindex(actual.index)
    np.testing.assert_allclose(actual, expected, rtol=1e-10, atol=1e-8, err_msg=metric)
    return len(actual)

cpi = values("cpi").unstack()
count = compare("inflation_rate", ((cpi / cpi.shift(12, axis=1) - 1) * 100).stack())
count += compare("trade_balance_12m", values("exports_12m") - values("imports_12m"))
pop = values("population").unstack()
july = pop.loc[:, pop.columns.month == 7].copy()
july.columns = july.columns - pd.DateOffset(months=6)
for output, base in [("gdp_per_capita", "gdp_nominal"), ("gdp_per_capita_real", "gdp_real")]:
    count += compare(output, values(base) / july.stack())
print(f"Verified {len(groups)} series, {source.value.count()} observations, {count} derived values")
