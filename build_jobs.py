"""
Job market tracker data: Ontario job vacancies and offered wages by occupation (StatCan).

    python build_jobs.py            # download only if StatCan released new data, then rebuild
    python build_jobs.py --force    # re-download and rebuild

Source: StatCan table 14-10-0444-01 (Job Vacancy and Wage Survey), quarterly, not
seasonally adjusted, 2015 on. The weekly GitHub Actions refresh runs this script.

Outputs (in data/clean/)
------------------------
jobs.csv            Ontario and Canada, every quarter: job vacancies and average offered
                    hourly wage for all occupations, the 10 broad occupational categories
                    and the major groups (NOC 2021)
jobs_forecast.csv   Ontario vacancies forecast for the next 4 quarters, with an 80% range
jobs_outlook.csv    per occupation: vacancies over the past year, the change from the year
                    before, the forecast for the next year and its growth, and the wage
jobs_accuracy.json  how each forecasting model did on held-out quarters, and which is used
jobs_sources.json   the table's release time, so a run with nothing new stops early

    python build_jobs.py --forecast-only   # redo the forecast from jobs.csv (no download)
"""

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

from statcan_ingest import CLEAN_DIR, clean_table, download_table, get_metadata_many, read_table

JOBS_PATH = os.path.join(CLEAN_DIR, "jobs.csv")
SOURCES_PATH = os.path.join(CLEAN_DIR, "jobs_sources.json")

# 14-10-0444-01: job vacancies and average offered hourly wage by occupation (NOC 2021),
# quarterly, not seasonally adjusted, 2015 on. Its occupation list runs from all
# occupations down to unit groups; we keep the 10 broad categories and the major groups.
PID = "14100444"
GEOS = ["Ontario", "Canada"]
LEVELS = {1: "broad", 2: "major"}   # digits in the NOC code -> level name


def load_sources():
    if os.path.exists(SOURCES_PATH):
        with open(SOURCES_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def tidy(table):
    """Cleaned StatCan rows -> one row per quarter, region and occupation: vacancies, wage."""
    noc = table["national_occupational_classification"]
    code = noc.str.extract(r"\[(\d+)\]\s*$")[0]
    total = noc.str.lower().str.startswith("total")
    level = code.str.len().map(LEVELS)
    keep = total | level.notna()
    rows = table[keep].assign(
        noc_code=code[keep].fillna("T"),
        level=level[keep].fillna("total"),
        occupation=noc[keep].str.replace(r"\s*\[\d+\]\s*$", "", regex=True),
    )
    stat = rows["statistics"].str.lower()
    rows = rows.assign(measure=None)
    rows.loc[stat.str.contains("vacanc"), "measure"] = "vacancies"
    rows.loc[stat.str.contains("wage"), "measure"] = "wage"
    rows = rows.dropna(subset=["measure"])
    wide = (rows.pivot_table(index=["ref_date", "geo", "level", "noc_code", "occupation"],
                             columns="measure", values="value", aggfunc="first")
            .reset_index())
    wide.columns.name = None
    for column in ("vacancies", "wage"):
        if column not in wide:
            wide[column] = float("nan")
    return wide.sort_values(["geo", "level", "noc_code", "ref_date"])[
        ["ref_date", "geo", "level", "noc_code", "occupation", "vacancies", "wage"]]


def fetch(force=False):
    """Download the table if StatCan has a new release. Returns True if jobs.csv changed."""
    meta = get_metadata_many([PID])[PID]
    previous = load_sources().get(PID, {})
    if not force and os.path.exists(JOBS_PATH) and previous.get("release_time") == meta["releaseTime"]:
        print(f"[{PID}] no new release since the last build ({meta['releaseTime']})")
        return False

    zip_path = download_table(PID, force=force, meta=meta)
    table = clean_table(read_table(zip_path, filters={"GEO": GEOS}))
    print(f"[{PID}] statistics: {sorted(table['statistics'].unique())}")
    jobs = tidy(table)
    print(f"[{PID}] {len(jobs):,} rows: " + ", ".join(
        f"{lvl} {n}" for lvl, n in jobs.groupby("level")["noc_code"].nunique().items()))
    os.makedirs(CLEAN_DIR, exist_ok=True)
    jobs.to_csv(JOBS_PATH, index=False, date_format="%Y-%m-%d")
    with open(SOURCES_PATH, "w", encoding="utf-8") as f:
        json.dump({PID: {"title": meta["cubeTitleEn"], "release_time": meta["releaseTime"]}},
                  f, indent=2)
    return True


# ────────────────────────────────────────────────────────────────
# Forecast: which occupations will have more openings over the next year
# ────────────────────────────────────────────────────────────────
#
# Each occupation's quarterly vacancies (Ontario, not seasonally adjusted) are modelled on
# the log scale. Every candidate model is tested on held-out quarters: from each test
# origin, forecast the next 1-4 quarters using only the data before it, and compare with
# what StatCan then published. The baseline is the seasonal naive forecast (same quarter
# last year). There are three test periods, because the job market behaved very
# differently in each: before the pandemic (2018-2020), the fall from the 2022 peak, and
# the latest six quarters. A model replaces the baseline only if it beats it in every
# period; among those, the one with the lowest average error is used. The survey skipped
# mid-2020, so the recent periods use the quarters from late 2020 on.

FORECAST_PATH = os.path.join(CLEAN_DIR, "jobs_forecast.csv")
OUTLOOK_PATH = os.path.join(CLEAN_DIR, "jobs_outlook.csv")
ACCURACY_PATH = os.path.join(CLEAN_DIR, "jobs_accuracy.json")
REGION = "Ontario"
SEASON = 4                 # quarters in a year
HORIZON = 4                # quarters ahead
MIN_FIT = 12               # quarters a model needs before a test origin
PRE_PANDEMIC_END = "2020-01-01"
PRE_PANDEMIC_ORIGINS = 9   # test origins in the pre-pandemic period
RECENT_ORIGINS = 6         # test origins in each of the two recent periods
BASELINE = "seasonal_naive"
MODEL_LABELS = {
    "seasonal_naive": "Same quarter last year (baseline)",
    "half_growth": "Same quarter last year, plus half the past year's growth",
    "full_growth": "Same quarter last year, plus all of the past year's growth",
    "seasonal_smoothing": "Seasonal exponential smoothing (no trend)",
    "holt_winters": "Holt-Winters with a damped trend",
    "ensemble": "Average of the baseline and Holt-Winters",
}
PERIOD_LABELS = {"pre_pandemic": "Before the pandemic", "decline": "Fall from the 2022 peak",
                 "latest": "Latest six quarters"}

# Holt-Winters parameter grid, searched all at once (one column per combination).
_A, _B, _G, _P = np.meshgrid([0.1, 0.2, 0.3, 0.5, 0.7, 0.9], [0.0, 0.05, 0.1, 0.2],
                             [0.05, 0.1, 0.2, 0.4], [0.8, 0.9, 0.98], indexing="ij")
HW_GRID = tuple(g.ravel() for g in (_A, _B, _G, _P))


def _holt_winters(y, h, alpha, beta, gamma, phi):
    """
    Additive Holt-Winters (damped trend) for every parameter combination at once.
    Returns the in-sample one-step squared error per combination and the h-step forecasts
    (shape: combinations x h).
    """
    m = SEASON
    n_par = alpha.size
    level = np.full(n_par, y[:m].mean())
    trend = np.full(n_par, (y[m:2 * m].mean() - y[:m].mean()) / m)
    season = np.tile(y[:m] - y[:m].mean(), (n_par, 1))
    sse = np.zeros(n_par)
    for t in range(m, len(y)):
        s = season[:, t % m]
        pred = level + phi * trend + s
        sse += (y[t] - pred) ** 2
        new_level = alpha * (y[t] - s) + (1 - alpha) * (level + phi * trend)
        trend = beta * (new_level - level) + (1 - beta) * phi * trend
        season[:, t % m] = gamma * (y[t] - new_level) + (1 - gamma) * s
        level = new_level
    damp = np.cumsum(phi[:, None] ** np.arange(1, h + 1), axis=1)
    steps = np.arange(len(y), len(y) + h) % m
    return sse, level[:, None] + damp * trend[:, None] + season[:, steps]


def predict(model, y, h=HORIZON):
    """Forecast h quarters after log-vacancy history y (oldest first), on the log scale."""
    last_year = y[-SEASON:]
    repeat = np.array([last_year[i % SEASON] for i in range(h)])
    years_ahead = np.arange(h) // SEASON + 1
    growth = last_year.mean() - y[-2 * SEASON:-SEASON].mean()   # log change over the past year
    if model == "seasonal_naive":
        return repeat
    if model == "full_growth":
        return repeat + growth * years_ahead
    if model == "half_growth":
        return repeat + 0.5 * growth * years_ahead
    if model == "ensemble":
        return (repeat + predict("holt_winters", y, h)) / 2
    alpha, beta, gamma, phi = HW_GRID
    if model == "seasonal_smoothing":
        keep = (beta == 0) & (phi == phi.max())
        sse, fc = _holt_winters(y, h, alpha[keep], beta[keep], gamma[keep], phi[keep] * 0)
    else:
        sse, fc = _holt_winters(y, h, alpha, beta, gamma, phi)
    return fc[np.argmin(sse)]


def unbroken_tail(series):
    """
    The longest run of quarters ending at the last one, on the log scale. One missing
    quarter is filled in (log-linear); two or more in a row end the run.
    """
    series = series.dropna()
    series = series[series > 0].sort_index()
    if series.empty:
        return series
    quarters = series.index.to_period("Q").astype("int64")
    start = np.flatnonzero(np.diff(quarters) > 2)
    log_y = np.log(series.iloc[start[-1] + 1 if len(start) else 0:])
    full = pd.date_range(log_y.index[0], log_y.index[-1], freq="QS")
    return log_y.reindex(full).interpolate()


def backtest(log_y, origins):
    """Forecast from each of the last `origins` quarters; rows on the original scale."""
    rows = []
    values = log_y.to_numpy()
    n = len(values)
    for origin in range(max(MIN_FIT, n - origins), n):
        h = min(HORIZON, n - origin)
        for model in MODEL_LABELS:
            fc = predict(model, values[:origin], h)
            for step in range(h):
                rows.append((model, log_y.index[origin - 1], step + 1,
                             float(np.exp(values[origin + step])), float(np.exp(fc[step]))))
    return pd.DataFrame(rows, columns=["model", "origin", "horizon", "actual", "forecast"])


def score(errors):
    """Per model: WAPE (% of actual vacancies), bias, and how often it beat the baseline."""
    errors = errors.assign(abs_error=(errors["forecast"] - errors["actual"]).abs())
    key = ["occupation", "origin", "horizon"]
    base = errors[errors["model"] == BASELINE].set_index(key)["abs_error"]
    out = {}
    for model, rows in errors.groupby("model"):
        mine = rows.set_index(key)["abs_error"]
        out[model] = {
            "wape": round(100 * rows["abs_error"].sum() / rows["actual"].sum(), 2),
            "bias_pct": round(100 * (rows["forecast"].sum() / rows["actual"].sum() - 1), 2),
            "beats_baseline_share": round(float((mine < base.reindex(mine.index)).mean()), 3),
            "forecasts": int(len(rows)),
        }
    return out


def sign_test_p(wins, losses):
    """Two-sided sign test p-value (exact binomial), for paired forecast errors."""
    from math import comb
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def ontario_series(jobs):
    ontario = jobs[jobs["geo"] == REGION].copy()
    ontario["ref_date"] = pd.to_datetime(ontario["ref_date"])
    return {key: rows.set_index("ref_date")["vacancies"].sort_index()
            for key, rows in ontario.groupby(["level", "noc_code", "occupation"])}, ontario


def all_backtests(series_by_occ):
    """Held-out errors for every occupation, model and test period."""
    tests = []
    for (level, code, name), raw in series_by_occ.items():
        recent = unbroken_tail(raw)
        early = unbroken_tail(raw[raw.index <= PRE_PANDEMIC_END])
        parts = []
        if len(recent) >= MIN_FIT + 2 * RECENT_ORIGINS:
            bt = backtest(recent, 2 * RECENT_ORIGINS)
            cut = sorted(bt["origin"].unique())[RECENT_ORIGINS]
            parts.append(bt.assign(period=np.where(bt["origin"] < cut, "decline", "latest")))
        if len(early) >= MIN_FIT + 2:
            parts.append(backtest(early, PRE_PANDEMIC_ORIGINS).assign(period="pre_pandemic"))
        for bt in parts:
            tests.append(bt.assign(level=level, noc_code=code, occupation=name))
    return pd.concat(tests, ignore_index=True)


def choose_model(errors):
    """Scores per period on the broad categories; the champion; its paired test vs baseline."""
    broad = errors[errors["level"] == "broad"]
    by_period = {p: score(broad[broad["period"] == p]) for p in PERIOD_LABELS}
    passing = [m for m in MODEL_LABELS if m != BASELINE and all(
        by_period[p][m]["wape"] < by_period[p][BASELINE]["wape"] for p in PERIOD_LABELS)]
    mean_wape = {m: float(np.mean([by_period[p][m]["wape"] for p in PERIOD_LABELS]))
                 for m in MODEL_LABELS}
    champion = min(passing, key=mean_wape.get) if passing else BASELINE

    paired = (broad.assign(abs_error=(broad["forecast"] - broad["actual"]).abs())
              .pivot_table(index=["period", "occupation", "origin", "horizon"],
                           columns="model", values="abs_error"))
    wins = (paired[champion] < paired[BASELINE]).groupby(level="period").sum()
    losses = (paired[champion] > paired[BASELINE]).groupby(level="period").sum()
    paired_test = {p: {"wins": int(wins.get(p, 0)), "losses": int(losses.get(p, 0)),
                       "sign_test_p": round(sign_test_p(int(wins.get(p, 0)), int(losses.get(p, 0))), 4)}
                   for p in PERIOD_LABELS}
    return champion, by_period, mean_wape, passing, paired_test


def build_forecast(jobs):
    """Backtest the models, pick the champion, forecast every Ontario occupation."""
    series_by_occ, ontario = ontario_series(jobs)
    errors = all_backtests(series_by_occ)
    champion, by_period, mean_wape, passing, paired_test = choose_model(errors)

    # 80% range per horizon from the champion's held-out errors since 2020 (log scale).
    champ = errors[(errors["model"] == champion) & (errors["period"] != "pre_pandemic")]
    log_err = np.log(champ["actual"] / champ["forecast"])
    bands = log_err.groupby(champ["horizon"]).quantile([0.1, 0.9]).unstack()

    forecasts, outlook = [], []
    for (level, code, name), raw in series_by_occ.items():
        log_y = unbroken_tail(raw)
        if len(log_y) < 2 * SEASON:
            continue
        fc = predict(champion, log_y.to_numpy())
        last = log_y.index[-1]
        dates = pd.date_range(last + pd.DateOffset(months=3), periods=HORIZON, freq="QS")
        for step, (date, value) in enumerate(zip(dates, fc), start=1):
            forecasts.append({"level": level, "noc_code": code, "occupation": name,
                              "ref_date": date, "forecast": np.exp(value),
                              "low": np.exp(value + bands.loc[step, 0.1]),
                              "high": np.exp(value + bands.loc[step, 0.9])})
        past_year = float(np.exp(log_y.iloc[-SEASON:]).sum())
        year_before = float(np.exp(log_y.iloc[-2 * SEASON:-SEASON]).sum())
        next_year = float(np.exp(fc).sum())
        wages = ontario[ontario["noc_code"] == code].set_index("ref_date")["wage"].dropna()
        wage_latest = wages.iloc[-1] if len(wages) else np.nan
        wage_year_ago = wages.get(wages.index[-1] - pd.DateOffset(years=1), np.nan) if len(wages) else np.nan
        outlook.append({
            "level": level, "noc_code": code, "occupation": name, "latest_quarter": last,
            "vacancies_latest": float(np.exp(log_y.iloc[-1])),
            "vacancies_past_year": past_year,
            "change_past_year_pct": 100 * (past_year / year_before - 1),
            "vacancies_next_year": next_year,
            "growth_next_year_pct": 100 * (next_year / past_year - 1),
            "wage_latest": wage_latest,
            "wage_change_pct": 100 * (wage_latest / wage_year_ago - 1),
        })

    def window(period):
        origins = errors.loc[errors["period"] == period, "origin"]
        return [str(origins.min().date()), str(origins.max().date())]

    accuracy = {
        "region": REGION, "champion": champion, "champion_label": MODEL_LABELS[champion],
        "baseline": BASELINE, "baseline_label": MODEL_LABELS[BASELINE], "horizon": HORIZON,
        "rule": "Replaces the baseline only if it beats it in every test period; "
                "lowest average WAPE among those.",
        "periods": {p: {"label": label, "origins": window(p)} for p, label in PERIOD_LABELS.items()},
        "occupations_tested": {lvl: int(errors.loc[errors["level"] == lvl, "noc_code"].nunique())
                               for lvl in ("total", "broad", "major")},
        "models": MODEL_LABELS,
        "beat_baseline_every_period": passing,
        "mean_wape_broad": {m: round(v, 2) for m, v in mean_wape.items()},
        "scores_broad": by_period,
        "scores_major": {p: score(errors[(errors["level"] == "major") & (errors["period"] == p)])
                         for p in PERIOD_LABELS},
        "champion_vs_baseline_broad": paired_test,
        "range": "80% range from the model's held-out errors since 2020, by quarters ahead",
    }
    return pd.DataFrame(forecasts), pd.DataFrame(outlook), accuracy


def save_forecast(jobs):
    forecast, outlook, accuracy = build_forecast(jobs)
    forecast.to_csv(FORECAST_PATH, index=False, date_format="%Y-%m-%d", float_format="%.1f")
    outlook.to_csv(OUTLOOK_PATH, index=False, date_format="%Y-%m-%d", float_format="%.2f")
    with open(ACCURACY_PATH, "w", encoding="utf-8") as f:
        json.dump(accuracy, f, indent=2)
    print(f"Forecast model: {accuracy['champion_label']}")
    for period, scores in accuracy["scores_broad"].items():
        print(f"  {PERIOD_LABELS[period]}: WAPE " + ", ".join(
            f"{m} {s['wape']}%" for m, s in scores.items()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--force", action="store_true", help="re-download and rebuild")
    parser.add_argument("--forecast-only", action="store_true",
                        help="skip the StatCan check and rebuild the forecast from jobs.csv")
    args = parser.parse_args(argv)
    changed = False if args.forecast_only else fetch(force=args.force)
    if changed or args.forecast_only or args.force or not os.path.exists(FORECAST_PATH):
        save_forecast(pd.read_csv(JOBS_PATH, parse_dates=["ref_date"], dtype={"noc_code": str}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
