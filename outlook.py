"""Build the national outlook exclusively from exported monthly snapshots."""
import json
from html import escape
from pathlib import Path
from statistics import mean, stdev

RATES = {"unemployment_rate": "Unemployment", "inflation_rate": "Inflation (YoY)"}
TOTALS = {"Total employed, all industries", "Goods-producing sector",
          "Services-producing sector", "Wholesale and retail trade"}


def monthly(data, key, region="Canada", industry=""):
    row = data.get("series", {}).get(f"{key}|{industry}|{region}")
    if not row or row["f"] != "M":
        return {}
    year, month = map(int, row["s"].split("-"))
    return {year * 12 + month - 1 + i: v for i, v in enumerate(row["v"]) if v is not None}


def date(t):
    return f"{t // 12}-{t % 12 + 1:02}" if t is not None else "—"


def forecast(x, t, h):
    # Random walk with drift estimated over 60 consecutive monthly changes.
    values = [x.get(i) for i in range(t - 60, t + 1)]
    if None in values:
        return None
    changes = [b - a for a, b in zip(values, values[1:])]
    point = x[t] + h * mean(changes)
    se = stdev(changes)
    return point, 2.001 * se * h / 60**0.5, 2.001 * se * (h + h*h/60)**0.5


def backtest(series, last_month, horizon):
    model_errors, benchmark_errors = [], []
    covered = 0
    for target in range(last_month - 23, last_month + 1):
        origin = target - horizon
        fit = forecast(series, origin, horizon)
        if fit is None or target not in series:
            continue
        estimate, _, prediction_margin = fit
        actual = series[target]
        model_errors.append(abs(actual - estimate))
        benchmark_errors.append(abs(actual - series[origin]))
        covered += estimate - prediction_margin <= actual <= estimate + prediction_margin
    if not model_errors:
        return None, None, 0, 0
    return mean(model_errors), mean(benchmark_errors), covered, len(model_errors)


def gap(x, t):
    if any(i not in x for i in range(t - 14, t + 1)):
        return None
    averages = [mean(x[i-j] for j in range(3)) for i in range(t-12, t+1)]
    return round(averages[-1] - min(averages[:-1]), 10)


def fmt(v):
    return "—" if v is None else f"{v:.2f}"


def table(headers, rows, heat=False):
    def cell(v):
        style = ""
        if heat and isinstance(v, (int, float)):
            rgb = "190,79,26" if v > 0 else "0,115,145"
            style = f' style="background:rgba({rgb},{min(abs(v)/4, .65):.2f})"'
        return f"<td{style}>{escape(v if isinstance(v, str) else fmt(v))}</td>"

    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(map(cell, row)) + "</tr>" for row in rows)
    return f"<div><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def build(folder):
    root = Path(folder)
    ca = json.loads((root / "data.json").read_text())
    us_file = root / "us/data.json"
    us = json.loads(us_file.read_text()) if us_file.exists() else {}
    page = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<title>Canadian economic outlook</title><style>
:root{color-scheme:light dark}body{font:15px/1.5 system-ui;margin:12px}
h2{font-size:19px;margin:24px 0 4px}div{overflow:auto}table{width:100%;border-collapse:collapse;
font-variant-numeric:tabular-nums}th,td{text-align:right;padding:7px 10px;white-space:nowrap;
border-bottom:1px solid #8899aa55}th{background:#68889922}tr>:first-child{text-align:left}
</style><body>National snapshot · All available history, independent of dashboard filters.
Missing observations appear as —.<h2>Canada · Rate forecasts (%)</h2>"""]
    forecasts, comparisons, accuracy = [], [], []
    for key, label in RATES.items():
        x = monthly(ca, key)
        y = monthly(us, key, "United States")
        t = max(x, default=0)
        common = max(x.keys() & y.keys(), default=None)
        comparisons.append([label, date(common), x.get(common), y.get(common),
                            x[common]-y[common] if common is not None else None])
        for h in (1, 3, 6):
            model, benchmark, covered, count = backtest(x, t, h)
            window = f"{date(t-23)} – {date(t)}" if x else "—"
            coverage = f"{covered}/{count} ({covered/count:.0%})" if count else "—"
            accuracy.append([label, f"{h} mo", window, model, benchmark, coverage])
            fit = forecast(x, t, h)
            if not fit:
                forecasts.append([label, f"+{h} mo", "Insufficient history", "—", "—", "—"])
                continue
            point, ci, pi = fit
            forecasts.append([label, date(t+h), point, f"{point-ci:.2f} to {point+ci:.2f}",
                              f"{point-pi:.2f} to {point+pi:.2f}", model if count == 24 else None])
    page.append(table(["Rate", "Target", "Estimate", "95% mean CI", "95% prediction interval",
                       "MAE (pp)"], forecasts))
    page.append("""Random walk with drift from the last 60 monthly changes. Student t intervals
assume independent normal changes. The confidence interval covers the expected rate.
The wider range includes future shocks. Persistence and structural breaks can reduce coverage.
Mean absolute error uses 24 rolling historical targets per horizon with revised data.""")
    page.append("""<details><summary style="cursor:pointer;font-weight:bold;padding:12px 0">Forecast accuracy</summary>
Each forecast uses the observations available through its forecast origin in the revised snapshot.
The benchmark carries the last observed rate forward. Lower mean absolute error (MAE)
indicates better accuracy. Both methods use the same eligible months in each target window.
Coverage counts observations inside the model’s 95% prediction interval.""")
    page.append(table(["Rate", "Horizon", "Target window", "Model MAE (pp)",
                       "Benchmark MAE (pp)", "Inside interval / tested"], accuracy))
    page.append("</details><h2>Recession risk · Canada</h2>")
    u = monthly(ca, "unemployment_rate")
    g = monthly(ca, "gdp_real_monthly")
    t = max(g, default=0)
    a = gap(u, max(u, default=0))
    b = None
    if all(i in g for i in range(t-5, t+1)):
        prior = sum(g[i] for i in range(t-5, t-2))
        if prior:
            b = 100*(sum(g[i] for i in range(t-2, t+1))/prior-1)
    def flag(value, test):
        return "—" if value is None else ("Warning" if test(value) else "Clear")
    page.append(table(["Signal", "Through", "Reading", "Trigger", "Status"], [
        ["Unemployment gap (pp)", date(max(u, default=None)), a, "≥ 0.50", flag(a, lambda v: v >= .5)],
        ["Real GDP (3m/3m %)", date(t or None), b, "< 0", flag(b, lambda v: v < 0)]]))
    page.append("""The gap compares three-month average unemployment with its lowest three-month
average in the preceding 12 months. GDP compares consecutive three-month averages.
These screening rules cannot establish a recession or its probability.
<h2>Canada and United States · Latest common month (%)</h2>""")
    page.append(table(["Rate", "Month", "Canada", "US", "Canada − US (pp)"], comparisons))
    page.append("Statistics Canada and FRED snapshots. National survey definitions differ.")
    for key, label in RATES.items():
        t = max(monthly(ca, key), default=0)
        if not t:
            continue
        months = range(t-5, t+1)
        page.append(f"<h2>{label} · Annual change by province (pp)</h2>Blue indicates decreases, orange increases. Colour saturates at ±2.6 points.")
        rows = []
        for region in ca["regions"]:
            if region["level"] == "province":
                x = monthly(ca, key, region["name"])
                rows.append([region["name"]] + [x[i]-x[i-12] if i in x and i-12 in x else None for i in months])
        page.append(table(["Province", *map(date, months)], rows, True))
    total = monthly(ca, "employment", industry="Total employed, all industries")
    t = max(total, default=0)
    page.append(f"<h2>Canadian employment growth · {date(t or None)}</h2>Industries ranked by annual growth. Aggregate categories excluded.")
    rows = []
    for name in set(ca["industries"]) - TOTALS:
        x = monthly(ca, "employment", industry=name)
        def growth(lag):
            return 100*(x[t]/x[t-lag]-1) if t in x and x.get(t-lag) else None
        rows.append([name, growth(3), growth(12), f"{x[t]-x[t-12]:+,.0f}" if t in x and t-12 in x else "—"])
    rows.sort(key=lambda r: (r[2] is None, -(r[2] or 0), r[0]))
    page.append(table(["Industry", "3 months (%)", "12 months (%)", "Annual job change"], rows))
    return "\n".join(page) + "</body></html>\n"


if __name__ == "__main__":
    root = Path(__file__).resolve().parent / "docs"
    (root / "outlook.html").write_text(build(root), encoding="utf-8")
