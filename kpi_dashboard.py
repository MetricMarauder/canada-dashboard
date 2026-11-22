"""
Canada economic KPI dashboard.

Reads data/clean/kpis.parquet (made by build_kpis.py) and shows GDP, GDP per
capita, population and unemployment for Canada and the provinces/territories.

Run from the project folder:
    streamlit run kpi_dashboard.py
"""

import os

import pandas as pd
import plotly.express as px
import streamlit as st

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
KPI_PATH = os.path.join(PROJECT_DIR, "data", "clean", "kpis.parquet")
CANADA = "Canada"

# One fixed colour per region, so a province looks the same in every chart.
GEO_COLOURS = dict(zip(
    ["Newfoundland and Labrador", "Prince Edward Island", "Nova Scotia", "New Brunswick",
     "Quebec", "Ontario", "Manitoba", "Saskatchewan", "Alberta", "British Columbia",
     "Yukon", "Northwest Territories", "Nunavut"],
    px.colors.qualitative.Dark24,
)) | {CANADA: "#888888"}

st.set_page_config(page_title="Canada KPI Dashboard", page_icon="🍁", layout="wide")


# ────────────────────────────────────────────────────────────────
# Data
# ────────────────────────────────────────────────────────────────

@st.cache_data
def load_kpis(file_mtime):
    """Load the KPI file. `file_mtime` makes the cache reload when the file changes."""
    return pd.read_parquet(KPI_PATH)


def series(kpis, kpi, regions=None):
    """All rows for one KPI, optionally limited to some regions."""
    rows = kpis[kpis["kpi"] == kpi]
    if regions is not None:
        rows = rows[rows["geo"].isin(regions)]
    return rows.sort_values("ref_date")


def latest_by_region(kpis, kpi):
    """Latest value of one KPI for every region (one row per region)."""
    return series(kpis, kpi).groupby("geo").tail(1).set_index("geo")


def year_over_year(rows):
    """Add value_year_ago and pct_change columns (same region, one year earlier)."""
    prev = rows[["geo", "ref_date", "value"]].copy()
    prev["ref_date"] = prev["ref_date"] + pd.DateOffset(years=1)
    out = rows.merge(prev.rename(columns={"value": "value_year_ago"}),
                     on=["geo", "ref_date"], how="left")
    out["pct_change"] = (out["value"] / out["value_year_ago"] - 1) * 100
    out["change"] = out["value"] - out["value_year_ago"]
    return out


# ────────────────────────────────────────────────────────────────
# Number formatting
# ────────────────────────────────────────────────────────────────

def money(value, digits=2):
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"${value / size:,.{digits}f}{suffix}"
    return f"${value:,.0f}"


def money_short(value):
    """Three significant figures: $3.25T, $382B, $76.0K (fits a narrow metric card)."""
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K"), (1, "")):
        if abs(value) >= size:
            scaled = value / size
            digits = 0 if abs(scaled) >= 100 else 1 if abs(scaled) >= 10 else 2
            return f"${scaled:,.{digits}f}{suffix}"
    return f"${value:,.0f}"


def people(value):
    if abs(value) >= 1e6:
        return f"{value / 1e6:,.2f}M"
    if abs(value) >= 1e3:
        return f"{value / 1e3:,.1f}K"
    return f"{value:,.0f}"


def period_label(date, frequency):
    if frequency == "annual":
        return f"{date:%Y}"
    if frequency == "quarterly":
        return f"{date:%b %Y}"   # population estimates are as of the 1st of the month
    return f"{date:%b %Y}"


# ────────────────────────────────────────────────────────────────
# Charts
# ────────────────────────────────────────────────────────────────

def line_chart(rows, title, y_title, y_format=None, reference=None):
    """Line per region. `reference` (rows for Canada) is drawn as a dashed grey line."""
    fig = px.line(rows, x="ref_date", y="value", color="geo",
                  color_discrete_map=GEO_COLOURS,
                  labels={"ref_date": "", "value": y_title, "geo": ""},
                  title=title)
    if reference is not None and not reference.empty:
        fig.add_scatter(x=reference["ref_date"], y=reference["value"], name=CANADA,
                        line=dict(color="#888", dash="dash"))
    fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=-0.15),
                      margin=dict(t=50, b=10))
    if y_format:
        fig.update_yaxes(tickformat=y_format)
    return fig


def ranked_bar(latest, title, x_title, text_format, canada_value=None, highlight=None):
    """Horizontal bars, regions sorted by value, with an optional Canada reference line."""
    data = latest.reset_index().sort_values("value")
    data["colour"] = ["Selected" if g == highlight else "Other" for g in data["geo"]]
    fig = px.bar(data, x="value", y="geo", orientation="h", color="colour",
                 color_discrete_map={"Selected": "#d62728", "Other": "#1f77b4"},
                 text=data["value"].map(text_format),
                 labels={"value": x_title, "geo": ""}, title=title)
    fig.update_traces(textposition="outside", cliponaxis=False)
    # Colouring splits the bars into two groups; keep them sorted by value anyway.
    fig.update_yaxes(categoryorder="array", categoryarray=data["geo"].tolist())
    fig.update_layout(showlegend=False, margin=dict(t=50, b=10, r=60),
                      height=max(300, 32 * len(data) + 80))
    if canada_value is not None:
        fig.add_vline(x=canada_value, line_dash="dash", line_color="#888",
                      annotation_text="Canada", annotation_position="top")
    return fig


# ────────────────────────────────────────────────────────────────
# Page
# ────────────────────────────────────────────────────────────────

st.title("🍁 Canada Economic Dashboard")

if not os.path.exists(KPI_PATH):
    st.error("No KPI file yet. Run `python build_kpis.py` in the project folder, "
             "or use **Refresh data** in the sidebar.")

with st.sidebar:
    st.header("Data")
    if st.button("Refresh data from StatCan", help="Downloads only tables StatCan has "
                 "re-released since the last refresh, then rebuilds the KPI file."):
        from build_kpis import build   # imported here: only needed for a refresh
        with st.spinner("Checking StatCan for new releases..."):
            try:
                build()
                st.success("KPI file rebuilt.")
            except Exception as error:   # show any download / parsing problem in the app
                st.error(f"Refresh failed: {error}")

if not os.path.exists(KPI_PATH):
    st.stop()

kpis = load_kpis(os.path.getmtime(KPI_PATH))
regions = (kpis[["geo", "geo_level"]].drop_duplicates()
           .assign(order=lambda d: d["geo_level"].map({"country": 0, "province": 1, "territory": 2}))
           .sort_values(["order", "geo"])["geo"].tolist())
provinces_and_territories = [r for r in regions if r != CANADA]

with st.sidebar:
    st.header("Filters")
    focus = st.selectbox("Headline region", regions, index=regions.index(CANADA))
    compare = st.multiselect(
        "Regions to compare in trend charts", provinces_and_territories,
        default=["Ontario", "Quebec", "British Columbia", "Alberta"],
    )
    first_year = int(kpis["ref_date"].dt.year.min())
    last_year = int(kpis["ref_date"].dt.year.max())
    years = st.slider("Years", first_year, last_year, (max(first_year, last_year - 25), last_year))
    real = st.toggle("Inflation-adjusted GDP (chained 2017 $)", value=False,
                     help="Off: current dollars (what was actually produced that year). "
                          "On: real dollars, so growth isn't inflated by rising prices.")

    sources = kpis.groupby("source_pid")["ref_date"].max()
    st.caption("Source: Statistics Canada tables "
               + ", ".join(p for p in sources.index if p != "derived")
               + ". Latest data: " + f"{kpis['ref_date'].max():%b %Y}.")

in_years = kpis["ref_date"].dt.year.between(*years)
view = kpis[in_years]
gdp_kpi = "gdp_real" if real else "gdp_nominal"
per_capita_kpi = "gdp_per_capita_real" if real else "gdp_per_capita"
dollars_note = "chained 2017 $" if real else "current $"

# ── Headline metrics for the chosen region ──────────────────────

st.subheader(f"{focus} at a glance")


def headline(column, kpi, label, fmt, delta_kind="pct", inverse=False):
    rows = year_over_year(series(kpis, kpi, [focus]))
    if rows.empty:
        column.metric(label, "n/a", help="Not published for this region")
        return
    last = rows.iloc[-1]
    if pd.isna(last["value_year_ago"]):
        delta = None
    elif delta_kind == "pts":
        delta = f"{last['change']:+.1f} pts y/y"
    else:
        delta = f"{last['pct_change']:+.1f}% y/y"
    period = period_label(last["ref_date"], last["frequency"])
    # Short label and value so the five cards fit on narrow screens; details in the tooltip.
    column.metric(f"{label} · {period}", fmt(last["value"]), delta,
                  delta_color="inverse" if inverse else "normal",
                  help=f"{last['kpi_label']}, {period}. Change is versus one year earlier.")


c1, c2, c3, c4, c5 = st.columns(5)
headline(c1, gdp_kpi, "GDP", money_short)
growth_rows = year_over_year(series(kpis, "gdp_real", [focus])).dropna(subset=["pct_change"])
if len(growth_rows) >= 2:
    this_year, last_year_row = growth_rows.iloc[-1], growth_rows.iloc[-2]
    c2.metric(f"Growth · {this_year['ref_date']:%Y}",
              f"{this_year['pct_change']:+.1f}%",
              f"{this_year['pct_change'] - last_year_row['pct_change']:+.1f} pts",
              help="Real (inflation-adjusted) GDP growth; change is versus the prior "
                   "year's growth rate.")
else:
    c2.metric("Growth", "n/a")
headline(c3, per_capita_kpi, "Per capita", money_short)
headline(c4, "population", "Population", people)
headline(c5, "unemployment_rate", "Jobless", lambda v: f"{v:.1f}%",
         delta_kind="pts", inverse=True)
if focus == CANADA:
    monthly = year_over_year(series(kpis, "gdp_real_monthly"))
    last = monthly.iloc[-1]
    st.caption(f"Most recent monthly real GDP ({last['ref_date']:%B %Y}): "
               f"{money(last['value'])} annualized, {last['pct_change']:+.1f}% vs a year earlier.")

# ── Tabs ────────────────────────────────────────────────────────

overview, gdp_tab, per_capita_tab, jobs_tab, pop_tab, data_tab = st.tabs(
    ["Provinces compared", "GDP", "GDP per capita", "Unemployment", "Population", "Data"])

with overview:
    gdp_latest = latest_by_region(kpis, gdp_kpi)
    gdp_year = gdp_latest["ref_date"].max()
    growth = year_over_year(series(kpis, "gdp_real"))
    growth = growth[growth["ref_date"] == gdp_year].set_index("geo")["pct_change"]
    pop = year_over_year(series(kpis, "population"))
    pop_latest = pop.groupby("geo").tail(1).set_index("geo")
    unemployment = latest_by_region(kpis, "unemployment_rate")
    canada_gdp = gdp_latest.loc[CANADA, "value"]

    table = pd.DataFrame({
        f"GDP {gdp_year:%Y} ($B)": (gdp_latest["value"] / 1e9).round(1),
        "Share of GDP": gdp_latest["value"] / canada_gdp * 100,
        f"Real growth {gdp_year:%Y}": growth,
        "GDP per capita ($)": latest_by_region(kpis, per_capita_kpi)["value"].round(0),
        "Population (M)": pop_latest["value"] / 1e6,
        "Pop. growth (1 yr)": pop_latest["pct_change"],
        "Unemployment": unemployment["value"],
    }).reindex(regions)

    st.caption(f"Latest available period for each measure. Unemployment is "
               f"{unemployment['ref_date'].max():%B %Y}; population is "
               f"{pop_latest['ref_date'].max():%B %Y}. The Labour Force Survey "
               "doesn't cover the territories.")
    number = st.column_config.NumberColumn
    st.dataframe(
        table, use_container_width=True, height=(len(table) + 1) * 35 + 3,
        column_config={
            table.columns[0]: number(format="localized", help=dollars_note),
            table.columns[1]: st.column_config.ProgressColumn(
                format="%.1f%%", min_value=0, max_value=100,
                help="Share of Canada's GDP"),
            table.columns[2]: number(format="%+.1f%%", help="Real GDP, vs previous year"),
            table.columns[3]: number(format="localized", help=dollars_note),
            table.columns[4]: number(format="%.2f"),
            table.columns[5]: number(format="%+.2f%%"),
            table.columns[6]: number(format="%.1f%%", help="Unemployment rate"),
        },
    )

with gdp_tab:
    left, right = st.columns(2)
    with left:
        monthly = series(view, "gdp_real_monthly")
        fig = line_chart(monthly, "Canada's real GDP, monthly",
                         "Chained 2017 $ (annualized)")
        st.plotly_chart(fig, use_container_width=True)
    with right:
        latest = latest_by_region(kpis, gdp_kpi).drop(CANADA)
        st.plotly_chart(ranked_bar(
            latest, f"GDP by province/territory, {latest['ref_date'].max():%Y} ({dollars_note})",
            "GDP", money, highlight=focus), use_container_width=True)

    if compare:
        st.plotly_chart(line_chart(
            series(view, gdp_kpi, compare), f"GDP over time ({dollars_note})", "GDP"),
            use_container_width=True)
        growth = year_over_year(series(kpis, "gdp_real", compare))
        growth = growth[growth["ref_date"].dt.year.between(*years)].dropna(subset=["pct_change"])
        canada_growth = year_over_year(series(kpis, "gdp_real", [CANADA]))
        canada_growth = canada_growth[canada_growth["ref_date"].dt.year.between(*years)]
        fig = line_chart(growth.assign(value=growth["pct_change"]),
                         "Real GDP growth, year over year", "% change",
                         reference=canada_growth.assign(value=canada_growth["pct_change"]))
        fig.add_hline(y=0, line_color="#ccc")
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("Pick regions to compare in the sidebar to see GDP trends.")

with per_capita_tab:
    left, right = st.columns([2, 3])
    latest = latest_by_region(kpis, per_capita_kpi)
    with left:
        st.plotly_chart(ranked_bar(
            latest.drop(CANADA), f"GDP per person, {latest['ref_date'].max():%Y} ({dollars_note})",
            "Dollars per person", lambda v: f"${v / 1e3:,.0f}K",
            canada_value=latest.loc[CANADA, "value"], highlight=focus),
            use_container_width=True)
    with right:
        st.plotly_chart(line_chart(
            series(view, per_capita_kpi, compare), f"GDP per person over time ({dollars_note})",
            "Dollars per person", y_format="$,.0f",
            reference=series(view, per_capita_kpi, [CANADA])), use_container_width=True)
    st.caption("GDP divided by the population on July 1 of the same year. The territories' "
               "small populations and resource output make their per-person figures high.")

with jobs_tab:
    left, right = st.columns([2, 3])
    latest = latest_by_region(kpis, "unemployment_rate")
    with left:
        st.plotly_chart(ranked_bar(
            latest.drop(CANADA), f"Unemployment rate, {latest['ref_date'].max():%B %Y}",
            "%", lambda v: f"{v:.1f}%", canada_value=latest.loc[CANADA, "value"],
            highlight=focus), use_container_width=True)
    with right:
        st.plotly_chart(line_chart(
            series(view, "unemployment_rate", compare), "Unemployment rate, monthly",
            "% of labour force", reference=series(view, "unemployment_rate", [CANADA])),
            use_container_width=True)
    st.caption("Seasonally adjusted, people aged 15 and over. Not published for the territories.")

with pop_tab:
    left, right = st.columns([2, 3])
    with left:
        st.plotly_chart(ranked_bar(
            pop_latest.drop(CANADA).assign(value=lambda d: d["pct_change"]),
            f"Population growth, year to {pop_latest['ref_date'].max():%B %Y}",
            "% change", lambda v: f"{v:+.2f}%",
            canada_value=pop_latest.loc[CANADA, "pct_change"], highlight=focus),
            use_container_width=True)
    with right:
        st.plotly_chart(line_chart(
            series(view, "population", compare), "Population", "People", y_format=",.0f"),
            use_container_width=True)

with data_tab:
    chosen = st.multiselect("KPIs", sorted(kpis["kpi"].unique()),
                            default=sorted(kpis["kpi"].unique()))
    rows = view[view["kpi"].isin(chosen) & view["geo"].isin([focus] + compare)]
    st.caption(f"{len(rows):,} rows for {focus}"
               + (f" and {len(compare)} compared regions" if compare else "")
               + f", {years[0]}–{years[1]}.")
    st.dataframe(rows, use_container_width=True, hide_index=True,
                 column_config={"ref_date": st.column_config.DateColumn("ref_date")})
    st.download_button("Download as CSV", rows.to_csv(index=False).encode("utf-8"),
                       file_name="canada_kpis.csv", mime="text/csv")
