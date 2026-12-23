"""
United States economic KPI dashboard: the second page of the Streamlit app
(run `streamlit run kpi_dashboard.py` and pick "United States" in the sidebar).

Reads data/clean/us_kpis.parquet (made by build_us_kpis.py from FRED) and shows the
same views as the web page at docs/us/: a state map, states compared, GDP, GDP per
capita, unemployment, inflation, jobs by industry, trade, population and the data.
"""

import json
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
CLEAN_DIR = os.path.join(PROJECT_DIR, "data", "clean")
KPI_PATH = os.path.join(CLEAN_DIR, "us_kpis.parquet")
SOURCES_PATH = os.path.join(CLEAN_DIR, "us_kpis_sources.json")
US = "United States"
ALL_INDUSTRIES = "Total nonfarm"
RUNNING_AVERAGE_YEARS = 5
TRADE_PARTNERS = ["Canada", "Mexico", "China", "European Union", "Japan", "Germany",
                  "United Kingdom", "South Korea", "India"]
# Same series colours as the web page.
TRADE_COLOURS = {"Exports": "#1f77b4", "Imports": "#ff7f0e", "Balance": "#2ca02c"}

st.set_page_config(page_title="United States KPI Dashboard", page_icon="🇺🇸", layout="wide")


# ── Data ────────────────────────────────────────────────────────────────────

@st.cache_data
def load_kpis(file_mtime):
    """Load the KPI file. `file_mtime` makes the cache reload when the file changes."""
    return pd.read_parquet(KPI_PATH)


def series(kpis, kpi, regions=None, category=""):
    rows = kpis[(kpis["kpi"] == kpi) & (kpis["category"] == category)]
    if regions is not None:
        rows = rows[rows["geo"].isin(regions)]
    return rows.sort_values("ref_date")


def latest_by_region(kpis, kpi, category=""):
    return series(kpis, kpi, category=category).groupby("geo").tail(1).set_index("geo")


def year_over_year(rows):
    """Add value_year_ago, change and pct_change (same region and category, a year earlier)."""
    keys = ["geo", "category", "ref_date"]
    prev = rows[keys + ["value"]].copy()
    prev["ref_date"] = prev["ref_date"] + pd.DateOffset(years=1)
    out = rows.merge(prev.rename(columns={"value": "value_year_ago"}), on=keys, how="left")
    out["pct_change"] = (out["value"] / out["value_year_ago"] - 1) * 100
    out["change"] = out["value"] - out["value_year_ago"]
    return out


def running_average(rows, months=RUNNING_AVERAGE_YEARS * 12):
    """
    Average of each month and the ones before it, for one region's monthly rows.
    The line starts once the history covers a full window. Months with no rate
    (October 2025 and 2026: October 2025 CPI was never published) are left out of the average.
    """
    monthly = rows.set_index("ref_date")["value"].sort_index().asfreq("MS")
    average = monthly.rolling(months, min_periods=1).mean()
    full_window = average.index >= monthly.index[0] + pd.DateOffset(months=months - 1)
    return average[full_window & monthly.notna()]


def state_date(latest):
    """Latest date among the states only: national figures often come out a month earlier."""
    return latest.drop(US, errors="ignore")["ref_date"].max()


def latest_with_change(kpis, kpi, category=""):
    """Latest row per region, with its change from a year earlier."""
    return year_over_year(series(kpis, kpi, category=category)).groupby("geo").tail(1).set_index("geo")


# ── Number formatting ───────────────────────────────────────────────────────

def money(value, digits=2):
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"${value / size:,.{digits}f}{suffix}"
    return f"${value:,.0f}"


def money_short(value):
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K"), (1, "")):
        if abs(value) >= size:
            scaled = value / size
            digits = 0 if abs(scaled) >= 100 else 1 if abs(scaled) >= 10 else 2
            return f"${scaled:,.{digits}f}{suffix}"
    return f"${value:,.0f}"


def signed_money(value):
    return ("−" if value < 0 else "") + money_short(abs(value))


def people(value):
    if abs(value) >= 1e6:
        return f"{value / 1e6:,.2f}M"
    if abs(value) >= 1e3:
        return f"{value / 1e3:,.1f}K"
    return f"{value:,.0f}"


# ── Charts ──────────────────────────────────────────────────────────────────

def line_chart(rows, title, y_title, colours, y_format=None, reference=None):
    """Line per region. `reference` (rows for the US) is drawn as a dashed grey line."""
    fig = px.line(rows, x="ref_date", y="value", color="geo", color_discrete_map=colours,
                  labels={"ref_date": "", "value": y_title, "geo": ""}, title=title)
    if reference is not None and not reference.empty:
        fig.add_scatter(x=reference["ref_date"], y=reference["value"], name=US,
                        line=dict(color="#888", dash="dash"))
    fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=-0.15),
                      margin=dict(t=50, b=10))
    if y_format:
        fig.update_yaxes(tickformat=y_format)
    return fig


def ranked_bar(latest, title, x_title, text_format, us_value=None, highlight=None,
               label_col="geo", row_height=19, top=None):
    """Horizontal bars sorted by value, with an optional US reference line."""
    data = latest.reset_index().dropna(subset=["value"]).sort_values("value")
    if top:
        data = data.tail(top)
    data["colour"] = ["Selected" if g == highlight else "Other" for g in data[label_col]]
    fig = px.bar(data, x="value", y=label_col, orientation="h", color="colour",
                 color_discrete_map={"Selected": "#d62728", "Other": "#1f77b4"},
                 text=data["value"].map(text_format),
                 labels={"value": x_title, label_col: ""}, title=title)
    fig.update_traces(textposition="auto" if (data["value"] < 0).any() else "outside",
                      cliponaxis=False, insidetextanchor="middle", textfont_size=10)
    fig.update_yaxes(categoryorder="array", categoryarray=data[label_col].tolist(), tickfont_size=11)
    fig.update_layout(showlegend=False, margin=dict(t=50, b=10, r=60),
                      height=max(300, row_height * len(data) + 90))
    if us_value is not None:
        fig.add_vline(x=us_value, line_dash="dash", line_color="#888",
                      annotation_text="US", annotation_position="top")
    return fig


def state_map(values, codes, title, colour_scale, text_format, highlight=None):
    """Map of the states, each shaded by its value (indexed by state name)."""
    values = values.drop(US, errors="ignore").dropna()
    names = values.index.tolist()
    fig = go.Figure(go.Choropleth(
        locationmode="USA-states", locations=[codes[n] for n in names], z=values.values,
        text=names, customdata=[[n] for n in names], hovertext=[text_format(v) for v in values],
        hovertemplate="<b>%{text}</b><br>%{hovertext}<extra></extra>", colorscale=colour_scale,
        marker_line_color=["black" if n == highlight else "white" for n in names],
        marker_line_width=[3 if n == highlight else 0.8 for n in names],
        colorbar=dict(thickness=14, title="")))
    fig.update_geos(scope="usa", bgcolor="rgba(0,0,0,0)", showland=True,
                    landcolor="rgba(128,128,128,0.16)", showlakes=True, lakecolor="rgba(70,130,200,0.22)")
    fig.update_layout(title=title, height=560, margin=dict(t=50, b=0, l=0, r=0))
    return fig


def flows_chart(view, region, title):
    parts = [("exports_12m", "Exports"), ("imports_12m", "Imports"), ("trade_balance_12m", "Balance")]
    rows = pd.concat([series(view, kpi, [region]).assign(series=name) for kpi, name in parts])
    fig = px.line(rows.assign(value=rows["value"] / 1e9), x="ref_date", y="value", color="series",
                  color_discrete_map=TRADE_COLOURS,
                  labels={"ref_date": "", "value": "Billions of dollars", "series": ""}, title=title)
    fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=-0.15), margin=dict(t=50, b=10))
    fig.update_yaxes(tickprefix="$", ticksuffix="B")
    return fig


def paired_bar(frame, names, title):
    """Two bars per row; `frame` has a 'label' column and one column per name."""
    long = frame.melt(id_vars="label", value_vars=names, var_name="series", value_name="value").dropna()
    order = frame.sort_values(names[0])["label"].tolist()
    fig = px.bar(long, x="value", y="label", color="series", barmode="group", orientation="h",
                 color_discrete_map=TRADE_COLOURS, text=long["value"].map(money_short), title=title,
                 labels={"value": "", "label": "", "series": ""})
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_yaxes(categoryorder="array", categoryarray=order)
    fig.update_layout(legend=dict(orientation="h", y=-0.08), margin=dict(t=50, b=10, r=70),
                      height=max(320, 36 * len(frame) + 110))
    return fig


def industry_snapshot(kpis, geo):
    """Each industry's share of all jobs and job growth for one region's latest month."""
    rows = year_over_year(kpis[(kpis["kpi"] == "employment") & (kpis["geo"] == geo)].sort_values("ref_date"))
    month = rows["ref_date"].max()
    rows = rows[rows["ref_date"] == month].set_index("category")
    total = rows.loc[ALL_INDUSTRIES, "value"]
    rows = rows.drop(ALL_INDUSTRIES).copy()
    rows["share"] = rows["value"] / total * 100
    return rows, month, total


def share_growth_chart(snapshot, title, region, us=None):
    """Two panels sharing one list of industries: share of jobs (left), job growth (right)."""
    data = snapshot.sort_values("share")
    order = data.index.tolist()
    fig = make_subplots(rows=1, cols=2, shared_yaxes=True, horizontal_spacing=0.03,
                        subplot_titles=("Share of all jobs", "Job growth, past 12 months"))
    if us is not None:
        us = us.reindex(order)
        grey = dict(color="#9e9e9e")
        fig.add_bar(y=order, x=us["share"], orientation="h", marker=grey, width=0.25, name=US,
                    legendgroup="us", hovertemplate="%{y}<br>US: %{x:.1f}% of jobs<extra></extra>", row=1, col=1)
        fig.add_bar(y=order, x=us["pct_change"], orientation="h", marker=grey, width=0.25, name=US,
                    legendgroup="us", showlegend=False,
                    hovertemplate="%{y}<br>US: %{x:+.1f}%<extra></extra>", row=1, col=2)
    hover = [f"{people(v)} jobs (was {people(a)})" for v, a in zip(data["value"], data["value_year_ago"])]
    fig.add_bar(y=order, x=data["share"], orientation="h", marker_color="#5b6abf", width=0.45, name=region,
                text=data["share"].map(lambda v: f"{v:.1f}%"), textposition="outside", hovertext=hover,
                hovertemplate="%{y}<br>%{x:.1f}% of jobs<br>%{hovertext}<extra></extra>",
                showlegend=us is not None, row=1, col=1)
    fig.add_bar(y=order, x=data["pct_change"], orientation="h", width=0.45,
                marker_color=["#2ca02c" if v >= 0 else "#d62728" for v in data["pct_change"]],
                text=data["pct_change"].map(lambda v: f"{v:+.1f}%"), textposition="outside",
                hovertext=[f"{c:+,.0f} jobs" for c in data["change"]],
                hovertemplate="%{y}<br>%{x:+.1f}% (%{hovertext})<extra></extra>",
                showlegend=False, row=1, col=2)
    fig.add_vline(x=0, line_color="#999", row=1, col=2)
    fig.update_traces(cliponaxis=False)
    span, top_share = data["pct_change"].abs().max(), data["share"].max()
    if us is not None:
        span, top_share = max(span, us["pct_change"].abs().max()), max(top_share, us["share"].max())
    fig.update_xaxes(range=[-span * 1.35, span * 1.35], ticksuffix="%", row=1, col=2)
    fig.update_xaxes(range=[0, top_share * 1.25], ticksuffix="%", row=1, col=1)
    fig.update_yaxes(categoryorder="array", categoryarray=order)
    fig.update_layout(title=title, height=max(420, (38 if us is not None else 30) * len(order) + 150),
                      barmode="group", bargap=0.2, margin=dict(t=80, b=10, r=30),
                      legend=dict(orientation="h", y=-0.06, x=0.5, xanchor="center"))
    return fig


# ── Page ────────────────────────────────────────────────────────────────────

st.title("🇺🇸 United States Economic Dashboard")
st.caption("Sources: U.S. Bureau of Economic Analysis, Bureau of Labor Statistics and Census Bureau, via "
           "[FRED](https://fred.stlouisfed.org/), Federal Reserve Bank of St. Louis.")

with st.sidebar:
    st.header("Data")
    if st.button("Download the latest from FRED",
                 help="Takes a few minutes. The weekly GitHub refresh does this automatically."):
        from build_us_kpis import build
        with st.spinner("Downloading from FRED..."):
            try:
                changed = build()
                st.success("Updated with new FRED data." if changed else "No new data.")
            except Exception as error:
                st.warning(f"Couldn't reach FRED ({error}). Showing the last downloaded data.")

if not os.path.exists(KPI_PATH):
    st.error("No US KPI file yet. Run `python build_us_kpis.py` in the project folder.")
    st.stop()

kpis = load_kpis(os.path.getmtime(KPI_PATH))
region_table = kpis[["geo", "geo_code", "geo_level"]].drop_duplicates("geo")
regions = [US] + sorted(region_table.loc[region_table["geo"] != US, "geo"])
states = regions[1:]
codes = dict(zip(region_table["geo"], region_table["geo_code"]))
# One fixed colour per state, spread around the colour wheel (same as the web page).
colours = {s: f"hsl({round(i * 137.508) % 360}, 65%, 45%)" for i, s in enumerate(states)} | {US: "#888888"}

if "us_pending_focus" in st.session_state:
    st.session_state["us_focus"] = st.session_state.pop("us_pending_focus")

with st.sidebar:
    with st.expander("Source series and latest data"):
        with open(SOURCES_PATH, encoding="utf-8") as f:
            sources = json.load(f)["series"]
        st.dataframe(pd.DataFrame([{"FRED series": k, "What": s["title"], "Latest data": s["release_time"]}
                                   for k, s in sources.items()]), hide_index=True, use_container_width=True)
    st.header("Filters")
    focus = st.selectbox("Headline region", regions, index=0, key="us_focus")
    compare = st.multiselect("Compare states", states,
                             default=["California", "Texas", "New York", "Florida"], key="us_compare")
    last_year = int(kpis["ref_date"].dt.year.max())
    years = st.slider("Years", 1976, last_year, (last_year - 25, last_year), key="us_years")
    real = st.toggle("Inflation-adjusted GDP (chained 2017 $)", value=False, key="us_real",
                     help="Off: current dollars (what was actually produced that year). "
                          "On: real dollars, so growth isn't inflated by rising prices.")

view = kpis[kpis["ref_date"].dt.year.between(*years)]
gdp_kpi = "gdp_real" if real else "gdp_nominal"
per_capita_kpi = "gdp_per_capita_real" if real else "gdp_per_capita"
dollars_note = "chained 2017 $" if real else "current $"

# ── Headline metrics ────────────────────────────────────────────

st.subheader(f"{focus} at a glance")


def headline(column, kpi, label, fmt, delta_kind="pct", inverse=False, geo=None, category=""):
    geo = geo or focus
    rows = series(view, kpi, [geo], category).dropna(subset=["value"])
    if rows.empty:
        column.metric(label, "n/a", help="No observations in the selected years")
        return
    first, last = rows.iloc[0], rows.iloc[-1]
    delta = None
    if len(rows) > 1:
        baseline = headline_period(first)
        if delta_kind == "pts":
            delta = f"{last['value'] - first['value']:+.1f} pp since {baseline}"
        elif first["value"] != 0:
            delta = f"{(last['value'] / first['value'] - 1) * 100:+.1f}% since {baseline}"
    column.metric(f"{label} · {headline_period(last)}", fmt(last["value"]), delta,
                  delta_color="inverse" if inverse else "normal", help=last["kpi_label"])


def headline_period(row):
    return f"{row['ref_date']:%Y}" if row["frequency"] == "annual" else f"{row['ref_date']:%b %Y}"


c1, c2, c3, c4, c5, c6 = st.columns(6)
headline(c1, gdp_kpi, "GDP", money_short)
growth_rows = series(view, "gdp_real", [focus]).dropna(subset=["value"])
if len(growth_rows) > 1 and growth_rows.iloc[0]["value"] != 0:
    first, last = growth_rows.iloc[0], growth_rows.iloc[-1]
    growth = (last["value"] / first["value"] - 1) * 100
    c2.metric("Real GDP growth", f"{growth:+.1f}%",
              help=f"Cumulative growth from {headline_period(first)} to {headline_period(last)}.")
else:
    c2.metric("Real GDP growth", "n/a")
headline(c3, per_capita_kpi, "Per capita", money_short)
headline(c4, "employment", "Jobs", people, category=ALL_INDUSTRIES)
headline(c5, "unemployment_rate", "Jobless", lambda v: f"{v:.1f}%", delta_kind="pts", inverse=True)
# The BLS doesn't publish a CPI for each state, so states show the national rate.
headline(c6, "inflation_rate", "Inflation" if focus == US else "US inflation", lambda v: f"{v:.1f}%",
         delta_kind="pts", inverse=True, geo=US)
if focus == US:
    gdp_periods = series(view, "gdp_real_quarterly").dropna(subset=["value"])
    if not gdp_periods.empty:
        first, last = gdp_periods.iloc[0], gdp_periods.iloc[-1]
        caption = f"Quarterly real GDP ({headline_period(last)}): {money(last['value'])} annualized"
        if len(gdp_periods) > 1 and first["value"] != 0:
            change = (last["value"] / first["value"] - 1) * 100
            caption += f", {change:+.1f}% since {headline_period(first)}"
        st.caption(caption + ".")

# ── Shared calculations ─────────────────────────────────────────

pop_latest = latest_with_change(kpis, "population")
gdp_latest = latest_by_region(kpis, gdp_kpi)
gdp_year = latest_by_region(kpis, "gdp_real")["ref_date"].max()
real_growth = year_over_year(series(kpis, "gdp_real"))
real_growth_latest = real_growth[real_growth["ref_date"] == gdp_year].set_index("geo")["pct_change"]
unemployment = latest_by_region(kpis, "unemployment_rate")
jobs_latest = latest_with_change(kpis, "employment", ALL_INDUSTRIES)
industries = sorted(kpis.loc[kpis["kpi"] == "employment", "category"].unique(),
                    key=lambda c: (c != ALL_INDUSTRIES, c))

(map_tab, overview, gdp_tab, per_capita_tab, jobs_tab, inflation_tab, industry_tab,
 share_growth_tab, trade_tab, pop_tab, data_tab) = st.tabs(
    ["Map", "States compared", "GDP", "GDP per capita", "Unemployment", "Inflation",
     "Jobs by industry", "Industry share & growth", "Trade", "Population", "Data"])

with map_tab:
    left, _ = st.columns([1, 1])
    map_choice = left.selectbox("Colour the map by", [
        "Unemployment rate", "Job growth (past 12 months)", f"GDP per capita ({dollars_note})",
        "Real GDP growth", "Population growth", "Goods trade balance (12 months)"], key="us_map_choice")
    if map_choice == "Unemployment rate":
        values, scale, fmt = unemployment["value"], "Reds", lambda v: f"{v:.1f}%"
        title = f"Unemployment rate, {state_date(unemployment):%B %Y}"
    elif map_choice.startswith("Job growth"):
        values, scale, fmt = jobs_latest["pct_change"], "RdYlGn", lambda v: f"{v:+.1f}%"
        title = f"Job growth, year to {state_date(jobs_latest):%B %Y}"
    elif map_choice.startswith("GDP per capita"):
        per_cap = latest_by_region(kpis, per_capita_kpi)
        values, scale, fmt = per_cap["value"], "Greens", lambda v: f"${v / 1e3:,.0f}K"
        title = f"GDP per person, {per_cap['ref_date'].max():%Y} ({dollars_note})"
    elif map_choice == "Real GDP growth":
        values, scale, fmt = real_growth_latest, "RdYlGn", lambda v: f"{v:+.1f}%"
        title = f"Real GDP growth, {gdp_year:%Y}"
    elif map_choice == "Population growth":
        values, scale, fmt = pop_latest["pct_change"], "Blues", lambda v: f"{v:+.1f}%"
        title = f"Population growth, year to July {pop_latest['ref_date'].max():%Y}"
    else:
        balance = latest_by_region(kpis, "trade_balance_12m")
        values, scale, fmt = balance["value"], "RdYlGn", signed_money
        title = f"Goods trade balance, 12 months to {state_date(balance):%b %Y}"

    event = st.plotly_chart(state_map(values, codes, title, scale, fmt, highlight=focus),
                            use_container_width=True, on_select="rerun", selection_mode="points",
                            key="us_map")
    # Clicking a state makes it the headline region (once per new click).
    points = event.selection.points if event and event.selection else []
    clicked = points[0]["customdata"][0] if points and points[0].get("customdata") else None
    if clicked != st.session_state.get("us_map_last_click"):
        st.session_state["us_map_last_click"] = clicked
        if clicked and clicked != focus:
            st.session_state["us_pending_focus"] = clicked
            st.rerun()
    st.caption("Click a state to make it the headline region. Hover for the value. "
               "DC is too small to see; pick it from the headline region list.")

with overview:
    table = pd.DataFrame({
        f"GDP {gdp_latest['ref_date'].max():%Y} ($B)": (gdp_latest["value"] / 1e9).round(1),
        "Share of GDP": gdp_latest["value"] / gdp_latest.loc[US, "value"] * 100,
        f"Real growth {gdp_year:%Y}": real_growth_latest,
        "GDP per capita ($)": latest_by_region(kpis, per_capita_kpi)["value"].round(0),
        "Population (M)": pop_latest["value"] / 1e6,
        "Pop. growth (1 yr)": pop_latest["pct_change"],
        "Unemployment": unemployment["value"],
        "Job growth (1 yr)": jobs_latest["pct_change"],
    }).reindex(regions)
    st.caption(f"Latest available period for each measure. State unemployment and jobs are "
               f"{state_date(unemployment):%B %Y} (the US figures can be a month newer), population "
               f"July {pop_latest['ref_date'].max():%Y}. There's no inflation column: the BLS doesn't publish "
               "a CPI for each state.")
    number = st.column_config.NumberColumn
    st.dataframe(table, use_container_width=True, height=(len(table) + 1) * 35 + 3, column_config={
        table.columns[0]: number(format="localized", help=dollars_note),
        table.columns[1]: st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=15,
                                                          help="Share of US GDP"),
        table.columns[2]: number(format="%+.1f%%", help="Real GDP, vs previous year"),
        table.columns[3]: number(format="localized", help=dollars_note),
        table.columns[4]: number(format="%.2f"),
        table.columns[5]: number(format="%+.2f%%"),
        table.columns[6]: number(format="%.1f%%", help="Unemployment rate"),
        table.columns[7]: number(format="%+.1f%%", help="Nonfarm payroll jobs, vs a year earlier"),
    })

with gdp_tab:
    left, right = st.columns(2)
    with left:
        st.plotly_chart(line_chart(series(view, "gdp_real_quarterly"), "US real GDP, quarterly",
                                   "Chained 2017 $ (annualized)", colours), use_container_width=True)
    with right:
        latest = gdp_latest.drop(US)
        st.plotly_chart(ranked_bar(latest, f"The 20 biggest state economies, {latest['ref_date'].max():%Y} "
                                   f"({dollars_note})", "GDP", lambda v: money(v, 1), highlight=focus,
                                   row_height=24, top=20), use_container_width=True)
    if compare:
        st.plotly_chart(line_chart(series(view, gdp_kpi, compare), f"GDP over time ({dollars_note})", "GDP",
                                   colours), use_container_width=True)
        growth = real_growth[real_growth["geo"].isin(compare) & real_growth["ref_date"].dt.year.between(*years)]
        us_growth = real_growth[(real_growth["geo"] == US) & real_growth["ref_date"].dt.year.between(*years)]
        fig = line_chart(growth.dropna(subset=["pct_change"]).assign(value=lambda d: d["pct_change"]),
                         "Real GDP growth, year over year", "% change", colours,
                         reference=us_growth.dropna(subset=["pct_change"]).assign(value=lambda d: d["pct_change"]))
        fig.add_hline(y=0, line_color="#ccc")
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("Pick states to compare in the sidebar to see GDP trends.")
    st.caption("State GDP is from the BEA and starts in 1997. The 50 states and DC add up to slightly less "
               "than US GDP, which also counts federal activity overseas.")

with per_capita_tab:
    left, right = st.columns([2, 3])
    latest = latest_by_region(kpis, per_capita_kpi)
    with left:
        st.plotly_chart(ranked_bar(latest.drop(US), f"GDP per person, {latest['ref_date'].max():%Y} "
                                   f"({dollars_note})", "Dollars per person", lambda v: f"${v / 1e3:,.0f}K",
                                   us_value=latest.loc[US, "value"], highlight=focus), use_container_width=True)
    with right:
        st.plotly_chart(line_chart(series(view, per_capita_kpi, compare), f"GDP per person over time "
                                   f"({dollars_note})", "Dollars per person", colours, y_format="$,.0f",
                                   reference=series(view, per_capita_kpi, [US])), use_container_width=True)
    st.caption("GDP divided by the July 1 population of the same year. DC's figure is high because many "
               "people who work there live in Maryland and Virginia.")

with jobs_tab:
    left, right = st.columns([2, 3])
    with left:
        st.plotly_chart(ranked_bar(unemployment.drop(US), f"Unemployment rate, "
                                   f"{state_date(unemployment):%B %Y}", "%", lambda v: f"{v:.1f}%",
                                   us_value=unemployment.loc[US, "value"], highlight=focus),
                        use_container_width=True)
    with right:
        st.plotly_chart(line_chart(series(view, "unemployment_rate", compare), "Unemployment rate, monthly",
                                   "% of labor force", colours,
                                   reference=series(view, "unemployment_rate", [US])), use_container_width=True)
    st.caption("Seasonally adjusted, people aged 16 and over (BLS).")

with inflation_tab:
    # The US monthly rate with its running average (there's no CPI for each state).
    # Average the full history first, so the first year shown has its earlier months too.
    average = running_average(series(kpis, "inflation_rate", [US]))
    average = average[average.index.year.isin(range(years[0], years[1] + 1))]
    monthly_rate = series(view, "inflation_rate", [US])
    fig = go.Figure()
    fig.add_scatter(x=monthly_rate["ref_date"], y=monthly_rate["value"], name="Monthly rate",
                    mode="lines", line=dict(color="#999", width=1.5), hovertemplate="%{y:.1f}%")
    fig.add_scatter(x=average.index, y=average, name=f"{RUNNING_AVERAGE_YEARS}-year running average",
                    mode="lines", line=dict(color="#d62728", width=3), hovertemplate="%{y:.1f}%")
    fig.add_hline(y=2, line_dash="dot", line_color="#2ca02c", annotation_text="Federal Reserve 2% goal",
                  annotation_position="top left")
    fig.update_layout(title="US inflation trend", yaxis_title="% change vs a year earlier",
                      hovermode="x unified", legend=dict(orientation="h", y=-0.15), margin=dict(t=50, b=10))
    st.plotly_chart(fig, use_container_width=True)
    inf = series(kpis, "inflation_rate", [US]).iloc[-1]
    st.caption(f"12-month change in the all-items Consumer Price Index for all urban consumers (not seasonally "
               f"adjusted): {inf['value']:.1f}% in {inf['ref_date']:%B %Y}. The running average is the mean of "
               f"the latest {RUNNING_AVERAGE_YEARS * 12} monthly rates ({RUNNING_AVERAGE_YEARS} years); October 2025 CPI "
               "wasn't published (government shutdown), so the October 2025 and October 2026 rates are missing "
               "and left out of the average. The Fed's 2% goal is set on a "
               "different measure (PCE prices), which usually runs a little lower. The BLS doesn't publish a "
               "CPI for each state, so there's no state breakdown.")

with industry_tab:
    industry = st.selectbox("Industry for the trend chart", industries, key="us_industry")
    snapshot, month, total = industry_snapshot(kpis, focus)
    st.plotly_chart(ranked_bar(snapshot, f"Jobs by industry in {focus}, {month:%B %Y}", "Jobs", people,
                               highlight=industry, label_col="category", row_height=32),
                    use_container_width=True)
    trend_regions = [g for g in dict.fromkeys([focus] + compare) if g != US]
    st.plotly_chart(line_chart(series(view, "employment", trend_regions, category=industry), f"{industry}: jobs",
                               "Jobs", colours, y_format=",.0f"), use_container_width=True)
    st.markdown(f"**Biggest changes over the past year in {focus}** "
                f"({month - pd.DateOffset(years=1):%B %Y} to {month:%B %Y})")
    changes = snapshot[["value", "value_year_ago", "change", "pct_change"]]
    changes.columns = ["Jobs now", "A year ago", "Change", "% change"]
    st.dataframe(changes.sort_values("Change", ascending=False), use_container_width=True, column_config={
        "Jobs now": st.column_config.NumberColumn(format="localized"),
        "A year ago": st.column_config.NumberColumn(format="localized"),
        "Change": st.column_config.NumberColumn(format="%+d"),
        "% change": st.column_config.NumberColumn(format="%+.1f%%")})
    st.caption("Nonfarm payroll jobs (BLS employer survey), seasonally adjusted. The 11 industries add up to "
               "total nonfarm jobs. Delaware, DC and Hawaii count mining and logging in construction.")

with share_growth_tab:
    snapshot, month, total = industry_snapshot(kpis, focus)
    us_snapshot = None if focus == US else industry_snapshot(kpis, US)[0]
    st.plotly_chart(share_growth_chart(snapshot, f"Jobs by industry in {focus}: how big, and how fast they're "
                                       f"growing ({month:%B %Y})", focus, us=us_snapshot), use_container_width=True)
    growing = snapshot.sort_values("pct_change", ascending=False)
    top, bottom = growing.iloc[0], growing.iloc[-1]
    st.caption(f"Left: each industry's share of the {people(total)} nonfarm jobs in {focus}. Right: change in "
               f"jobs from {month - pd.DateOffset(years=1):%B %Y} to {month:%B %Y}. Fastest growing: {top.name} "
               f"({top['pct_change']:+.1f}%); weakest: {bottom.name} ({bottom['pct_change']:+.1f}%)."
               + (" Thin grey bars show the US for comparison." if us_snapshot is not None else "")
               + " Hover a bar for job counts.")


def last_12(kind, partner):
    rows = series(kpis, f"partner_{kind}", [US], category=partner).tail(12)
    return rows["value"].sum() if len(rows) == 12 else None


with trade_tab:
    trade_latest = {kpi: latest_by_region(kpis, kpi) for kpi in ["exports_12m", "imports_12m", "trade_balance_12m"]}
    cols = st.columns(4)
    for col, (kpi, label, fmt, kind) in zip(cols, [
            ("exports_12m", "Exports", money_short, "pct"), ("imports_12m", "Imports", money_short, "pct"),
            ("trade_balance_12m", "Trade balance", signed_money, "money")]):
        rows = year_over_year(series(kpis, kpi, [focus]))
        if rows.empty:
            col.metric(label, "n/a")
            continue
        now = rows.iloc[-1]
        delta = (None if pd.isna(now["value_year_ago"]) else
                 f"{now['pct_change']:+.1f}% y/y" if kind == "pct" else
                 f"{'+' if now['change'] >= 0 else '−'}{money_short(abs(now['change']))} y/y")
        col.metric(f"{label} · 12 mo to {now['ref_date']:%b %Y}", fmt(now["value"]), delta,
                   delta_color="normal" if kpi in ("exports_12m", "trade_balance_12m") else "off")
    exports_now = trade_latest["exports_12m"]
    if focus == US:
        all_c, canada = last_12("exports", "All countries"), last_12("exports", "Canada")
        cols[3].metric(f"Sent to Canada · 12 mo to {exports_now.loc[US, 'ref_date']:%b %Y}",
                       f"{canada / all_c * 100:.1f}%" if all_c and canada else "n/a",
                       help="Share of US goods exports that went to Canada, the biggest buyer.")
    elif focus in exports_now.index:
        cols[3].metric(f"Share of US exports · 12 mo to {exports_now.loc[focus, 'ref_date']:%b %Y}",
                       f"{exports_now.loc[focus, 'value'] / exports_now.loc[US, 'value'] * 100:.1f}%",
                       help=f"{focus}'s share of all US goods exports.")

    left, right = st.columns(2)
    with left:
        st.plotly_chart(flows_chart(view, focus, f"{focus}: goods trade with other countries, 12-month totals"),
                        use_container_width=True)
    with right:
        balance = trade_latest["trade_balance_12m"].drop(US, errors="ignore")
        st.plotly_chart(ranked_bar(balance, f"Trade balance by state, 12 months to "
                                   f"{balance['ref_date'].max():%b %Y}", "Exports minus imports", signed_money,
                                   highlight=focus), use_container_width=True)
    left, right = st.columns(2)
    with left:
        exports = exports_now.drop(US, errors="ignore").sort_values("value").tail(15)
        frame = pd.DataFrame({"label": exports.index, "Exports": exports["value"].values,
                              "Imports": trade_latest["imports_12m"]["value"].reindex(exports.index).values})
        st.plotly_chart(paired_bar(frame, ["Exports", "Imports"], "The 15 biggest exporting states, 12 months to "
                                   f"{exports['ref_date'].max():%b %Y}"), use_container_width=True)
    with right:
        partner_end = series(kpis, "partner_exports", [US], category="All countries")["ref_date"].max()
        frame = pd.DataFrame([{"label": p, "Exports": last_12("exports", p), "Imports": last_12("imports", p)}
                              for p in TRADE_PARTNERS])
        st.plotly_chart(paired_bar(frame, ["Exports", "Imports"], f"The biggest US trading partners, 12 months "
                                   f"to {partner_end:%b %Y}"), use_container_width=True)
    st.caption("Goods only, Census Bureau, not seasonally adjusted, so these are totals over the latest 12 months. "
               "A state's exports are counted where the goods start their journey abroad, and imports where "
               "they're declared, which isn't always where they're made or used. Germany is also part of the EU "
               "total. There's no official data on trade between states.")

with pop_tab:
    left, right = st.columns([2, 3])
    with left:
        st.plotly_chart(ranked_bar(pop_latest.drop(US).assign(value=lambda d: d["pct_change"]),
                                   f"Population growth, year to July {pop_latest['ref_date'].max():%Y}",
                                   "% change", lambda v: f"{v:+.2f}%", us_value=pop_latest.loc[US, "pct_change"],
                                   highlight=focus), use_container_width=True)
    with right:
        st.plotly_chart(line_chart(series(view, "population", compare), "Population", "People", colours,
                                   y_format=",.0f"), use_container_width=True)
    st.caption("Census Bureau estimates of the resident population on July 1. The US figure is the sum of the "
               "50 states and DC.")

with data_tab:
    all_kpis = sorted(kpis["kpi"].unique())
    chosen = st.multiselect("KPIs", all_kpis, key="us_data_kpis",
                            default=[k for k in all_kpis if k != "employment" and not k.startswith("partner_")],
                            help="Employment and trading partners have a row per category, so they're off by default.")
    rows = view[view["kpi"].isin(chosen) & view["geo"].isin([focus] + compare)]
    st.caption(f"{len(rows):,} rows for {focus}" + (f" and {len(compare)} compared states" if compare else "")
               + f", {years[0]}–{years[1]}.")
    st.dataframe(rows, use_container_width=True, hide_index=True,
                 column_config={"ref_date": st.column_config.DateColumn("ref_date")})
    st.download_button("Download as CSV", rows.to_csv(index=False).encode("utf-8"),
                       file_name="us_kpis.csv", mime="text/csv")
