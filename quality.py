"""Canadian snapshot checks and revision history. Run before publishing."""
from pathlib import Path
import json
import runpy
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"


def validate(data, previous):
    now = pd.Timestamp(data["built"])
    current = data["series"]
    old = previous.get("series", {})
    missing = old.keys() - current.keys()
    if missing:
        raise ValueError(f"Lost series: {sorted(missing)[:5]}")
    revisions = []
    ends = {}
    for key, record in current.items():
        metric = key.split("|")[0]
        freq = record["f"]
        step = {"M": 1, "Q": 3, "A": 12}[freq]
        start = pd.Period(record["s"], freq="M")
        vals = np.array(record["v"], dtype=float)
        if not len(vals) or not np.isfinite(vals[-1]) or np.isinf(vals).any():
            raise ValueError(f"Invalid latest observation: {key}")
        end = start + step * (len(vals)-1)
        if end != ends.setdefault(metric, end) or end > now.to_period("M"):
            raise ValueError(f"Inconsistent reporting period: {key}, {end}")
        if (now.to_period("M").ordinal - end.ordinal) > {"M": 4, "Q": 7, "A": 36 if metric.endswith(("_exports", "_imports")) else 27}[freq]:
            raise ValueError(f"Stale series: {key} ends {end}")
        if metric in ("population", "gdp_real", "gdp_nominal", "hourly_wage") and np.any(vals <= 0):
            raise ValueError(f"Nonpositive value: {key}")
        if metric in ("exports_us_share", "unemployment_rate") and np.any((vals < 0) | (vals > 100)):
            raise ValueError(f"Out of bounds: {key}")
        if key not in old:
            continue
        prev = old[key]
        if (prev["s"], prev["f"]) != (record["s"], freq) or len(vals) < len(prev["v"]):
            raise ValueError(f"History changed coverage: {key}")
        for i, (a, b) in enumerate(zip(prev["v"], record["v"])):
            if a == b:
                continue
            if b is None:
                raise ValueError(f"Missing historical value: {key}, {start + step*i}")
            revisions.append(dict(snapshot=data["built"], series=key, period=str(start + step*i),
                                  previous=a, revised=b))
    return revisions


def finish(revisions):
    runpy.run_path(str(ROOT / "tests/check_canada_snapshot.py"))
    if revisions:
        with (DOCS / "revisions.jsonl").open("a", encoding="utf8") as out:
            for row in revisions:
                print(json.dumps(row), file=out)
    print(f"Confirmed snapshot. {len(revisions)} historical revisions.")
