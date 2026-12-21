"""
Canada economic KPI dashboard.

Reads data/clean/kpis.parquet (made by build_kpis.py) and shows GDP, GDP per
capita, population, unemployment, inflation and employment by industry for
Canada and the provinces/territories, including a clickable province map.

Data refresh: every few hours the app asks StatCan whether any source table has
a new release, and rebuilds the KPI file only if one does.

Run from the project folder:
    streamlit run kpi_dashboard.py
"""

import json
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
CLEAN_DIR = os.path.join(PROJECT_DIR, "data", "clean")
KPI_PATH = os.path.join(CLEAN_DIR, "kpis.parquet")
SOURCES_PATH = os.path.join(CLEAN_DIR, "kpis_sources.json")
# Job market tab (build_jobs.py, refreshed by the weekly GitHub Actions run).
JOBS_PATH = os.path.join(CLEAN_DIR, "jobs.csv")
JOBS_FORECAST_PATH = os.path.join(CLEAN_DIR, "jobs_forecast.csv")
JOBS_OUTLOOK_PATH = os.path.join(CLEAN_DIR, "jobs_outlook.csv")
JOBS_ACCURACY_PATH = os.path.join(CLEAN_DIR, "jobs_accuracy.json")
CANADA = "Canada"
RELEASE_CHECK_HOURS = 3
RUNNING_AVERAGE_YEARS = 5

# Employment categories that are sums of other categories (same list as build_kpis.py).
INDUSTRY_TOTALS = ["Total employed, all industries", "Goods-producing sector",
                   "Services-producing sector", "Wholesale and retail trade"]
ALL_INDUSTRIES = "Total employed, all industries"

# One fixed colour per region, so a province looks the same in every chart.
GEO_COLOURS = dict(zip(
    ["Newfoundland and Labrador", "Prince Edward Island", "Nova Scotia", "New Brunswick",
     "Quebec", "Ontario", "Manitoba", "Saskatchewan", "Alberta", "British Columbia",
     "Yukon", "Northwest Territories", "Nunavut"],
    px.colors.qualitative.Dark24,
)) | {CANADA: "#888888"}

# Where to put each region's marker on the map (approximate centre, lat/lon).
GEO_POSITIONS = {
    "Newfoundland and Labrador": (48.8, -56.0), "Prince Edward Island": (46.4, -63.2),
    "Nova Scotia": (44.9, -63.3), "New Brunswick": (46.6, -66.4),
    "Quebec": (51.5, -72.5), "Ontario": (49.5, -85.5), "Manitoba": (54.5, -97.5),
    "Saskatchewan": (54.0, -105.9), "Alberta": (54.5, -114.5),
    "British Columbia": (54.0, -124.5), "Yukon": (63.5, -135.5),
    "Northwest Territories": (64.5, -119.0), "Nunavut": (66.5, -96.0),
}

st.set_page_config(page_title="Canada KPI Dashboard", page_icon="🍁", layout="wide")


# ────────────────────────────────────────────────────────────────
# Data
# ────────────────────────────────────────────────────────────────

@st.cache_data(ttl=RELEASE_CHECK_HOURS * 60 * 60, show_spinner=False)
def refresh_if_released():
    """
    Ask StatCan whether any source table has a new release; rebuild if so.
    Cached, so this runs at most once every RELEASE_CHECK_HOURS for everyone.
    """
    from build_kpis import build   # imported here: the dashboard works without it
    try:
        return build()
    except Exception as error:
        # Return (and so cache) the failure, rather than raising: otherwise every click
        # during a StatCan outage would retry and wait on the network again.
        return {"error": str(error), "checked_at": pd.Timestamp.now().isoformat(timespec="seconds")}


@st.cache_data
def load_kpis(file_mtime):
    """Load the KPI file. `file_mtime` makes the cache reload when the file changes."""
    return pd.read_parquet(KPI_PATH)


@st.cache_data
def load_jobs(file_mtime):
    """Job market files: (quarterly data, forecast, outlook, accuracy), or None if missing."""
    paths = (JOBS_PATH, JOBS_FORECAST_PATH, JOBS_OUTLOOK_PATH, JOBS_ACCURACY_PATH)
    if not all(os.path.exists(p) for p in paths):
        return None
    read = dict(dtype={"noc_code": str})
    jobs = pd.read_csv(JOBS_PATH, parse_dates=["ref_date"], **read)
    forecast = pd.read_csv(JOBS_FORECAST_PATH, parse_dates=["ref_date"], **read)
    outlook = pd.read_csv(JOBS_OUTLOOK_PATH, parse_dates=["latest_quarter"], **read)
    with open(JOBS_ACCURACY_PATH, encoding="utf-8") as f:
        accuracy = json.load(f)
    return jobs, forecast, outlook, accuracy


def load_sources():
    if not os.path.exists(SOURCES_PATH):
        return {}
    with open(SOURCES_PATH, encoding="utf-8") as f:
        return json.load(f)


def series(kpis, kpi, regions=None, category=""):
    """All rows for one KPI (and category, for employment), optionally for some regions."""
    rows = kpis[(kpis["kpi"] == kpi) & (kpis["category"] == category)]
    if regions is not None:
        rows = rows[rows["geo"].isin(regions)]
    return rows.sort_values("ref_date")


def latest_by_region(kpis, kpi, category=""):
    """Latest value of one KPI for every region (one row per region)."""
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
    Only where all the months exist, so the line starts once there's a full window.
    """
    monthly = rows.set_index("ref_date")["value"].asfreq("MS")
    return monthly.rolling(months, min_periods=months).mean().dropna()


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
    return f"{date:%Y}" if frequency == "annual" else f"{date:%b %Y}"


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


def ranked_bar(latest, title, x_title, text_format, canada_value=None, highlight=None,
               label_col="geo"):
    """Horizontal bars sorted by value, with an optional Canada reference line."""
    data = latest.reset_index().sort_values("value")
    data["colour"] = ["Selected" if g == highlight else "Other" for g in data[label_col]]
    fig = px.bar(data, x="value", y=label_col, orientation="h", color="colour",
                 color_discrete_map={"Selected": "#d62728", "Other": "#1f77b4"},
                 text=data["value"].map(text_format),
                 labels={"value": x_title, label_col: ""}, title=title)
    # With negative bars, "auto" puts long bars' labels inside so they don't run into the
    # region names (same as the web page).
    fig.update_traces(textposition="auto" if (data["value"] < 0).any() else "outside",
                      cliponaxis=False, insidetextanchor="middle")
    # Colouring splits the bars into two groups; keep them sorted by value anyway.
    fig.update_yaxes(categoryorder="array", categoryarray=data[label_col].tolist())
    fig.update_layout(showlegend=False, margin=dict(t=50, b=10, r=60),
                      height=max(300, 32 * len(data) + 80))
    if canada_value is not None:
        fig.add_vline(x=canada_value, line_dash="dash", line_color="#888",
                      annotation_text="Canada", annotation_position="top")
    return fig


# Map colours that work on both of Streamlit's themes. Streamlit doesn't rerun the app
# when the viewer switches between light and dark, so instead of picking colours for one
# theme the map uses see-through greys and blues over the app's own background.
MAP_COLOURS = dict(land="rgba(128,128,128,0.16)", ocean="rgba(70,130,200,0.12)",
                   lake="rgba(70,130,200,0.22)", country="rgba(128,128,128,0.9)",
                   border="rgba(128,128,128,0.75)", outline="rgba(128,128,128,0.95)")
CANADA_SUBUNITS = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}


@st.cache_data(show_spinner=False)
def province_borders():
    """
    Lines between provinces and territories, from the world map Plotly itself uses.
    Draws only the lines two provinces share, so the coast and the US border aren't
    drawn twice. Returns (lats, lons) with None between lines, or None if offline.
    """
    try:
        topo = requests.get("https://cdn.plot.ly/un/world_50m.json", timeout=20).json()
    except (requests.RequestException, ValueError):
        return None
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        points = []
        for dx, dy in arc:
            x += dx
            y += dy
            points.append((x * sx + tx, y * sy + ty))
        arcs.append(points)

    def arc_ids(geometry):
        polygons = [geometry["arcs"]] if geometry["type"] == "Polygon" else geometry["arcs"]
        return [a if a >= 0 else ~a for polygon in polygons for ring in polygon for a in ring]

    uses = {}
    for g in topo["objects"]["subunits"]["geometries"]:
        if g.get("id") not in CANADA_SUBUNITS:
            continue
        ids = arc_ids(g)
        lon, lat = arcs[ids[0]][0]
        if lat < 41 or lon > -50:   # same two-letter code in Australia or Brazil
            continue
        for i in set(ids):
            uses[i] = uses.get(i, 0) + 1
    lats, lons = [], []
    for i, n in uses.items():
        if n >= 2:
            for x, y in arcs[i]:
                lons.append(x)
                lats.append(y)
            lons.append(None)
            lats.append(None)
    return lats, lons


def province_map(values, title, colour_scale, text_format, sizes, highlight=None):
    """
    Bubble map of Canada: one bubble per region, coloured by value, sized by population.
    `values` is indexed by region name.
    """
    data = pd.DataFrame({"geo": values.index, "value": values.values})
    data = data[data["geo"].isin(GEO_POSITIONS)]
    data["lat"] = data["geo"].map(lambda g: GEO_POSITIONS[g][0])
    data["lon"] = data["geo"].map(lambda g: GEO_POSITIONS[g][1])
    data["label"] = data["value"].map(text_format)
    # Bubble area grows with population, with a floor so small regions stay clickable.
    data["size"] = data["geo"].map(sizes).fillna(0).clip(lower=0) ** 0.5
    data["size"] = data["size"].clip(lower=data["size"].max() * 0.25)

    colours = MAP_COLOURS
    fig = px.scatter_geo(data, lat="lat", lon="lon", color="value", size="size",
                         size_max=55, text="label", hover_name="geo",
                         custom_data=["geo"], color_continuous_scale=colour_scale,
                         hover_data={"lat": False, "lon": False, "size": False,
                                     "label": True, "value": False},
                         title=title)
    fig.update_traces(textposition="middle center",
                      textfont=dict(color="black", size=11),
                      marker=dict(line=dict(width=[3 if g == highlight else 0.5
                                                   for g in data["geo"]],
                                            color=colours["outline"])))
    borders = province_borders()
    if borders:
        fig.add_scattergeo(lat=borders[0], lon=borders[1], mode="lines",
                           line=dict(color=colours["border"], width=1.2),
                           hoverinfo="skip", showlegend=False)
        # Draw the borders under the bubbles.
        fig.data = (fig.data[-1],) + fig.data[:-1]
    # Invisible anchors at every region (plus the far north and south) so the map is
    # framed the same way even when a measure isn't published for the territories.
    anchors = list(GEO_POSITIONS.values()) + [(43.0, -96.0), (71.0, -96.0)]
    fig.add_scattergeo(lat=[a[0] for a in anchors], lon=[a[1] for a in anchors],
                       mode="markers", marker=dict(size=1, opacity=0),
                       hoverinfo="skip", showlegend=False)
    # Conic projection (how Canada is usually mapped), zoomed to fit the anchors; this
    # works at any screen width.
    fig.update_geos(resolution=50, showcountries=True, countrycolor=colours["country"],
                    coastlinecolor=colours["country"], bgcolor="rgba(0,0,0,0)",
                    showland=True, landcolor=colours["land"], showlakes=True,
                    lakecolor=colours["lake"], showocean=True, oceancolor=colours["ocean"],
                    projection_type="conic conformal", projection_rotation_lon=-96,
                    projection_parallels=[49, 77], fitbounds="locations")
    fig.update_layout(height=560, margin=dict(t=50, b=0, l=0, r=0),
                      coloraxis_colorbar=dict(title=""))
    return fig


# ────────────────────────────────────────────────────────────────
# Page: data refresh
# ────────────────────────────────────────────────────────────────

st.title("🍁 Canada Economic Dashboard")
st.caption("Source: Statistics Canada. Contains information licensed under the "
           "[Open Government Licence – Canada](https://open.canada.ca/en/open-government-licence-canada).")

with st.sidebar:
    st.header("Data")
    if st.button("Check StatCan now",
                 help="Normally checked automatically every "
                      f"{RELEASE_CHECK_HOURS} hours. Downloads only re-released tables."):
        refresh_if_released.clear()

    try:
        with st.spinner("Checking StatCan for new releases..."):
            status = refresh_if_released()
        checked = pd.Timestamp(status["checked_at"])
        if "error" in status:
            raise RuntimeError(status["error"])
        if status["rebuilt"]:
            st.success(f"Updated with new StatCan data ({', '.join(status['changed'])}).")
        st.caption(f"Checked StatCan at {checked:%b %d, %H:%M}. "
                   + ("Data rebuilt." if status["rebuilt"] else "No new releases."))
    except Exception as error:   # offline, StatCan down, etc.: keep using the last build
        st.warning(f"Couldn't check StatCan ({error}). Showing the last downloaded data; "
                   "click **Check StatCan now** to try again.")

if not os.path.exists(KPI_PATH):
    st.error("No KPI file yet. Run `python build_kpis.py` in the project folder.")
    st.stop()

kpis = load_kpis(os.path.getmtime(KPI_PATH))
regions = (kpis[["geo", "geo_level"]].drop_duplicates()
           .assign(order=lambda d: d["geo_level"].map({"country": 0, "province": 1, "territory": 2}))
           .sort_values(["order", "geo"])["geo"].tolist())
provinces_and_territories = [r for r in regions if r != CANADA]

# A click on the map asks for a new headline region; apply it before the widget is drawn.
if "pending_focus" in st.session_state:
    st.session_state["focus"] = st.session_state.pop("pending_focus")

with st.sidebar:
    with st.expander("Source tables and release dates"):
        sources = load_sources()
        st.dataframe(
            pd.DataFrame([{"Table": pid, "Title": s["title"],
                           "Released": s["release_time"].replace("T", " ")}
                          for pid, s in sources.items()]),
            hide_index=True, use_container_width=True)

    st.header("Filters")
    focus = st.selectbox("Headline region", regions, index=regions.index(CANADA), key="focus")
    compare = st.multiselect(
        "Regions to compare in trend charts", provinces_and_territories,
        default=["Ontario", "Quebec", "British Columbia", "Alberta"],
    )
    last_year = int(kpis["ref_date"].dt.year.max())
    years = st.slider("Years", 1976, last_year, (last_year - 25, last_year))
    real = st.toggle("Inflation-adjusted GDP (chained 2017 $)", value=False,
                     help="Off: current dollars (what was actually produced that year). "
                          "On: real dollars, so growth isn't inflated by rising prices.")

view = kpis[kpis["ref_date"].dt.year.between(*years)]
gdp_kpi = "gdp_real" if real else "gdp_nominal"
per_capita_kpi = "gdp_per_capita_real" if real else "gdp_per_capita"
dollars_note = "chained 2017 $" if real else "current $"

# ── Headline metrics for the chosen region ──────────────────────

st.subheader(f"{focus} at a glance")


def headline(column, kpi, label, fmt, delta_kind="pct", inverse=False, category=""):
    rows = year_over_year(series(kpis, kpi, [focus], category))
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
    # Short label and value so the cards fit on narrow screens; details in the tooltip.
    column.metric(f"{label} · {period}", fmt(last["value"]), delta,
                  delta_color="inverse" if inverse else "normal",
                  help=f"{last['kpi_label']}, {period}. Change is versus one year earlier.")


c1, c2, c3, c4, c5, c6 = st.columns(6)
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
headline(c6, "inflation_rate", "Inflation", lambda v: f"{v:.1f}%",
         delta_kind="pts", inverse=True)
if focus == CANADA:
    monthly = year_over_year(series(kpis, "gdp_real_monthly"))
    last = monthly.iloc[-1]
    st.caption(f"Most recent monthly real GDP ({last['ref_date']:%B %Y}): "
               f"{money(last['value'])} annualized, {last['pct_change']:+.1f}% vs a year earlier.")

# ── Shared calculations ─────────────────────────────────────────

pop = year_over_year(series(kpis, "population"))
pop_latest = pop.groupby("geo").tail(1).set_index("geo")
gdp_latest = latest_by_region(kpis, gdp_kpi)
gdp_year = gdp_latest["ref_date"].max()
real_growth = year_over_year(series(kpis, "gdp_real"))
real_growth_latest = real_growth[real_growth["ref_date"] == gdp_year].set_index("geo")["pct_change"]
unemployment = latest_by_region(kpis, "unemployment_rate")
inflation_latest = latest_by_region(kpis, "inflation_rate")
industries = sorted(kpis.loc[kpis["kpi"] == "employment", "category"].unique(),
                    key=lambda c: (c != ALL_INDUSTRIES, c in INDUSTRY_TOTALS, c))

# ── Tabs ────────────────────────────────────────────────────────

(map_tab, overview, gdp_tab, per_capita_tab, jobs_tab, inflation_tab, industry_tab,
 share_growth_tab, job_market_tab, trade_tab, pop_tab, data_tab, outlook_tab) = st.tabs(
    ["Map", "Provinces compared", "GDP", "GDP per capita", "Unemployment", "Inflation",
     "Employment by industry", "Industry share & growth", "Job market", "Trade",
     "Population", "Data", "Outlook"])

with outlook_tab:
    import streamlit.components.v1 as components

    snapshot = os.path.join(PROJECT_DIR, "docs", "outlook.html")
    if os.path.isfile(snapshot):
        with open(snapshot, encoding="utf-8") as report:
            components.html(report.read(), height=780, scrolling=True)
    else:
        st.info("Export the static dashboard to generate the outlook.")

with map_tab:
    left, _ = st.columns([1, 1])
    map_choice = left.selectbox("Colour the map by", [
        "Unemployment rate", "Inflation rate", f"GDP per capita ({dollars_note})",
        "Real GDP growth", "Population growth",
    ])

    if map_choice == "Unemployment rate":
        values = unemployment["value"]
        title = f"Unemployment rate, {unemployment['ref_date'].max():%B %Y}"
        scale, fmt = "Reds", lambda v: f"{v:.1f}%"
    elif map_choice == "Inflation rate":
        values = inflation_latest["value"]
        title = f"Inflation (CPI, 12-month change), {inflation_latest['ref_date'].max():%B %Y}"
        scale, fmt = "Oranges", lambda v: f"{v:.1f}%"
    elif map_choice.startswith("GDP per capita"):
        per_cap = latest_by_region(kpis, per_capita_kpi)
        values = per_cap["value"]
        title = f"GDP per person, {per_cap['ref_date'].max():%Y} ({dollars_note})"
        scale, fmt = "Greens", lambda v: f"${v / 1e3:,.0f}K"
    elif map_choice == "Real GDP growth":
        values = real_growth_latest
        title = f"Real GDP growth, {gdp_year:%Y}"
        scale, fmt = "RdYlGn", lambda v: f"{v:+.1f}%"
    else:   # Population growth
        values = pop_latest["pct_change"]
        title = f"Population growth, year to {pop_latest['ref_date'].max():%B %Y}"
        scale, fmt = "Blues", lambda v: f"{v:+.1f}%"

    values = values.drop(CANADA, errors="ignore").dropna()
    event = st.plotly_chart(
        province_map(values, title, scale, fmt, pop_latest["value"], highlight=focus),
        use_container_width=True, on_select="rerun", selection_mode="points", key="map")

    # Clicking a bubble makes that region the headline region (once per new click).
    points = [p for p in (event.selection.points if event and event.selection else [])
              if p.get("customdata")]          # ignore the invisible framing anchors
    clicked = points[0]["customdata"][0] if points else None
    if clicked != st.session_state.get("map_last_click"):
        st.session_state["map_last_click"] = clicked
        if clicked and clicked != focus:
            st.session_state["pending_focus"] = clicked
            st.rerun()

    missing = [g for g in GEO_POSITIONS if g not in values.index]
    st.caption("Click a bubble to make it the headline region. Bubble size shows population."
               + (f" Not published for: {', '.join(missing)}." if missing else ""))

with overview:
    table = pd.DataFrame({
        f"GDP {gdp_year:%Y} ($B)": (gdp_latest["value"] / 1e9).round(1),
        "Share of GDP": gdp_latest["value"] / gdp_latest.loc[CANADA, "value"] * 100,
        f"Real growth {gdp_year:%Y}": real_growth_latest,
        "GDP per capita ($)": latest_by_region(kpis, per_capita_kpi)["value"].round(0),
        "Population (M)": pop_latest["value"] / 1e6,
        "Pop. growth (1 yr)": pop_latest["pct_change"],
        "Unemployment": unemployment["value"],
        "Inflation": inflation_latest["value"],
    }).reindex(regions)

    st.caption(f"Latest available period for each measure. Unemployment and inflation are "
               f"{unemployment['ref_date'].max():%B %Y}; population is "
               f"{pop_latest['ref_date'].max():%B %Y}. The Labour Force Survey and the "
               "provincial CPI don't cover the territories.")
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
            table.columns[7]: number(format="%.1f%%", help="CPI, 12-month change"),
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
        latest = gdp_latest.drop(CANADA)
        st.plotly_chart(ranked_bar(
            latest, f"GDP by province/territory, {latest['ref_date'].max():%Y} ({dollars_note})",
            "GDP", money, highlight=focus), use_container_width=True)

    if compare:
        st.plotly_chart(line_chart(
            series(view, gdp_kpi, compare), f"GDP over time ({dollars_note})", "GDP"),
            use_container_width=True)
        growth = year_over_year(series(kpis, "gdp_real", compare))
        growth = growth[growth["ref_date"].dt.year.between(*years)].dropna(subset=["pct_change"])
        canada_growth = real_growth[(real_growth["geo"] == CANADA)
                                    & real_growth["ref_date"].dt.year.between(*years)]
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
    with left:
        st.plotly_chart(ranked_bar(
            unemployment.drop(CANADA),
            f"Unemployment rate, {unemployment['ref_date'].max():%B %Y}",
            "%", lambda v: f"{v:.1f}%", canada_value=unemployment.loc[CANADA, "value"],
            highlight=focus), use_container_width=True)
    with right:
        st.plotly_chart(line_chart(
            series(view, "unemployment_rate", compare), "Unemployment rate, monthly",
            "% of labour force", reference=series(view, "unemployment_rate", [CANADA])),
            use_container_width=True)
    st.caption("Seasonally adjusted, people aged 15 and over. Not published for the territories.")

with inflation_tab:
    left, right = st.columns([2, 3])
    with left:
        st.plotly_chart(ranked_bar(
            inflation_latest.drop(CANADA),
            f"Inflation, {inflation_latest['ref_date'].max():%B %Y}",
            "% change in prices over 12 months", lambda v: f"{v:.1f}%",
            canada_value=inflation_latest.loc[CANADA, "value"], highlight=focus),
            use_container_width=True)
    with right:
        fig = line_chart(series(view, "inflation_rate", compare),
                         "Inflation rate, monthly", "% change vs a year earlier",
                         reference=series(view, "inflation_rate", [CANADA]))
        fig.add_hline(y=2, line_dash="dot", line_color="#2ca02c",
                      annotation_text="Bank of Canada 2% target",
                      annotation_position="top left")
        st.plotly_chart(fig, use_container_width=True)

    # The headline region's monthly rate with its running average (Canada for a territory).
    avg_region = focus if focus in inflation_latest.index else CANADA
    # Average the full history first, so the first year shown has its earlier months too.
    average = running_average(series(kpis, "inflation_rate", [avg_region]))
    average = average[average.index.year.isin(range(years[0], years[1] + 1))]
    monthly_rate = series(view, "inflation_rate", [avg_region])
    fig = go.Figure()
    fig.add_scatter(x=monthly_rate["ref_date"], y=monthly_rate["value"], name="Monthly rate",
                    mode="lines", line=dict(color="#999", width=1.5),
                    hovertemplate="%{y:.1f}%")
    fig.add_scatter(x=average.index, y=average, name=f"{RUNNING_AVERAGE_YEARS}-year running average",
                    mode="lines", line=dict(color="#d62728", width=3), hovertemplate="%{y:.1f}%")
    fig.add_hline(y=2, line_dash="dot", line_color="#2ca02c",
                  annotation_text="Bank of Canada 2% target", annotation_position="top left")
    fig.update_layout(title=f"Inflation trend, {avg_region}",
                      yaxis_title="% change vs a year earlier", hovermode="x unified",
                      legend=dict(orientation="h", y=-0.15), margin=dict(t=50, b=10))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("12-month change in the all-items Consumer Price Index (not seasonally "
               "adjusted). The running average is the mean of the latest "
               f"{RUNNING_AVERAGE_YEARS * 12} monthly rates ({RUNNING_AVERAGE_YEARS} years). Provincial CPI isn't published for the "
               "territories; the running average shows Canada for them.")

with industry_tab:
    industry = st.selectbox("Industry for the trend chart", industries, key="trend_industry")
    # Every industry for the headline region, with its change from a year earlier.
    jobs_focus = year_over_year(
        kpis[(kpis["kpi"] == "employment") & (kpis["geo"] == focus)].sort_values("ref_date"))
    if jobs_focus.empty:
        st.info(f"The Labour Force Survey doesn't publish employment by industry for {focus}. "
                "Pick Canada or a province as the headline region.")
    else:
        month = jobs_focus["ref_date"].max()
        mix = jobs_focus[(jobs_focus["ref_date"] == month)
                         & ~jobs_focus["category"].isin(INDUSTRY_TOTALS)].set_index("category")
        # Full width: industry names are long and get cut off in a narrow column.
        st.plotly_chart(ranked_bar(
            mix, f"Jobs by industry in {focus}, {month:%B %Y}", "People employed",
            people, highlight=industry, label_col="category"),
            use_container_width=True)
        trend = series(view, "employment", compare, category=industry)
        st.plotly_chart(line_chart(
            trend, f"{industry}: people employed", "People", y_format=",.0f"),
            use_container_width=True)

        st.markdown(f"**Biggest changes over the past year in {focus}** "
                    f"({month - pd.DateOffset(years=1):%B %Y} to {month:%B %Y})")
        changes = mix[["value", "value_year_ago", "change", "pct_change"]].sort_values("change")
        changes.columns = ["Jobs now", "A year ago", "Change", "% change"]
        st.dataframe(
            changes.sort_values("Change", ascending=False), use_container_width=True,
            column_config={
                "Jobs now": st.column_config.NumberColumn(format="localized"),
                "A year ago": st.column_config.NumberColumn(format="localized"),
                "Change": st.column_config.NumberColumn(format="%+d"),
                "% change": st.column_config.NumberColumn(format="%+.1f%%"),
            })
        st.caption("Labour Force Survey, seasonally adjusted. Industries are the 17 that add up "
                   "to total employment; sector totals are in the trend chart's list.")


def industry_snapshot(geo):
    """
    For one region's latest month: each industry's share of all jobs and its job growth
    over the past year. Returns (DataFrame indexed by industry, month) or (None, None).
    """
    rows = year_over_year(
        kpis[(kpis["kpi"] == "employment") & (kpis["geo"] == geo)].sort_values("ref_date"))
    if rows.empty:
        return None, None
    month = rows["ref_date"].max()
    rows = rows[rows["ref_date"] == month].set_index("category")
    total = rows.loc[ALL_INDUSTRIES, "value"]
    rows = rows[~rows.index.isin(INDUSTRY_TOTALS)].copy()
    rows["share"] = rows["value"] / total * 100
    return rows, month


def share_growth_chart(snapshot, title, region, canada=None):
    """
    Two panels sharing one list of industries (largest share at the top):
    left = share of all jobs, right = job growth over the past year.
    `canada` (same layout) adds a thin grey bar under each of the region's bars.
    """
    data = snapshot.sort_values("share")          # plotly draws the first row at the bottom
    order = data.index.tolist()
    fig = make_subplots(rows=1, cols=2, shared_yaxes=True, horizontal_spacing=0.03,
                        subplot_titles=("Share of all jobs", "Job growth, past 12 months"))

    if canada is not None:
        # Added first so each grey Canada bar sits just below the region's bar.
        canada = canada.reindex(order)
        grey = dict(color="#9e9e9e")
        fig.add_bar(y=order, x=canada["share"], orientation="h", marker=grey, width=0.25,
                    name="Canada", legendgroup="canada",
                    hovertemplate="%{y}<br>Canada: %{x:.1f}% of jobs<extra></extra>",
                    row=1, col=1)
        fig.add_bar(y=order, x=canada["pct_change"], orientation="h", marker=grey, width=0.25,
                    name="Canada", legendgroup="canada", showlegend=False,
                    hovertemplate="%{y}<br>Canada: %{x:+.1f}%<extra></extra>", row=1, col=2)

    hover = [f"{people(v)} jobs (was {people(a)})" for v, a in
             zip(data["value"], data["value_year_ago"])]
    fig.add_bar(y=order, x=data["share"], orientation="h", marker_color="#5b6abf",
                width=0.45, name=region,
                text=data["share"].map(lambda v: f"{v:.1f}%"), textposition="outside",
                hovertext=hover, hovertemplate="%{y}<br>%{x:.1f}% of jobs<br>%{hovertext}"
                "<extra></extra>", showlegend=canada is not None, row=1, col=1)
    fig.add_bar(y=order, x=data["pct_change"], orientation="h", width=0.45,
                marker_color=["#2ca02c" if v >= 0 else "#d62728" for v in data["pct_change"]],
                text=data["pct_change"].map(lambda v: f"{v:+.1f}%"), textposition="outside",
                hovertext=[f"{c:+,.0f} jobs" for c in data["change"]],
                hovertemplate="%{y}<br>%{x:+.1f}% (%{hovertext})<extra></extra>",
                showlegend=False, row=1, col=2)

    fig.add_vline(x=0, line_color="#999", row=1, col=2)
    fig.update_traces(cliponaxis=False)
    # Leave room for the outside labels on both ends of the growth bars.
    span = data["pct_change"].abs().max()
    top_share = data["share"].max()
    if canada is not None:
        span = max(span, canada["pct_change"].abs().max())
        top_share = max(top_share, canada["share"].max())
    fig.update_xaxes(range=[-span * 1.35, span * 1.35], ticksuffix="%", row=1, col=2)
    fig.update_xaxes(range=[0, top_share * 1.25], ticksuffix="%", row=1, col=1)
    fig.update_yaxes(categoryorder="array", categoryarray=order)
    rows_height = 38 if canada is not None else 30
    fig.update_layout(title=title, height=max(420, rows_height * len(order) + 150),
                      barmode="group", bargap=0.2, margin=dict(t=80, b=10, r=30),
                      legend=dict(orientation="h", y=-0.06, x=0.5, xanchor="center"))
    return fig


with share_growth_tab:
    snapshot, month = industry_snapshot(focus)
    if snapshot is None:
        st.info(f"The Labour Force Survey doesn't publish employment by industry for {focus}. "
                "Pick Canada or a province as the headline region.")
    else:
        canada_snapshot = None if focus == CANADA else industry_snapshot(CANADA)[0]
        st.plotly_chart(share_growth_chart(
            snapshot, f"Jobs by industry in {focus}: how big, and how fast they're growing "
            f"({month:%B %Y})", focus, canada=canada_snapshot), use_container_width=True)

        growing = snapshot.sort_values("pct_change", ascending=False)
        top, bottom = growing.iloc[0], growing.iloc[-1]
        st.caption(
            f"Left: each industry's share of the {people(snapshot['value'].sum())} jobs in "
            f"{focus}. Right: change in jobs from {month - pd.DateOffset(years=1):%B %Y} to "
            f"{month:%B %Y}. Fastest growing: {top.name} ({top['pct_change']:+.1f}%); "
            f"weakest: {bottom.name} ({bottom['pct_change']:+.1f}%)."
            + (" Thin grey bars show Canada for comparison." if canada_snapshot is not None else "")
            + " Labour Force Survey, seasonally adjusted; hover a bar for job counts.")

TRADE_PARTNERS = ["United States", "European Union", "China", "United Kingdom", "Mexico", "Japan",
                  "South Korea", "India"]


# Same series colours as the web page.
TRADE_COLOURS = {"Exports": "#1f77b4", "Imports": "#ff7f0e", "Balance": "#2ca02c",
                 "Sales to other provinces": "#9467bd", "Purchases from other provinces": "#8c564b",
                 "Exports to other countries": "#1f77b4", "Imports from other countries": "#ff7f0e",
                 "To other provinces": "#9467bd", "To other countries": "#1f77b4"}


def signed_money(value):
    return ("−" if value < 0 else "") + money_short(abs(value))


def flows_chart(region, parts, title):
    """Several dollar KPIs for one region over time, in billions."""
    rows = pd.concat([series(view, kpi, [region]).assign(series=name) for kpi, name in parts])
    fig = px.line(rows.assign(value=rows["value"] / 1e9), x="ref_date", y="value", color="series",
                  color_discrete_map=TRADE_COLOURS, labels={"ref_date": "", "value": "Billions of dollars", "series": ""}, title=title)
    fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=-0.15), margin=dict(t=50, b=10))
    fig.update_yaxes(tickprefix="$", ticksuffix="B")
    return fig


def paired_bar(frame, names, title):
    """Two bars per row; `frame` has a 'label' column and one column per name."""
    long = frame.melt(id_vars="label", value_vars=names, var_name="series", value_name="value").dropna()
    order = frame.sort_values(names[0])["label"].tolist()
    fig = px.bar(long, x="value", y="label", color="series", barmode="group", orientation="h",
                 color_discrete_map=TRADE_COLOURS, text=long["value"].map(money_short), title=title,
                 labels={"value": "Dollars", "label": "", "series": ""})
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_yaxes(categoryorder="array", categoryarray=order)
    fig.update_layout(legend=dict(orientation="h", y=-0.12), margin=dict(t=50, b=10, r=70),
                      height=max(320, 44 * len(frame) + 110))
    return fig


with trade_tab:
    st.subheader("Trade with other countries (goods)")
    trade_latest = {kpi: latest_by_region(kpis, kpi)
                    for kpi in ["exports_12m", "imports_12m", "trade_balance_12m", "exports_us_share"]}
    cols = st.columns(4)
    for col, (kpi, label, fmt, kind) in zip(cols, [
            ("exports_12m", "Exports", money_short, "pct"), ("imports_12m", "Imports", money_short, "pct"),
            ("trade_balance_12m", "Trade balance", signed_money, "money"),
            ("exports_us_share", "Sent to the US", lambda v: f"{v:.1f}%", "pts")]):
        rows = year_over_year(series(kpis, kpi, [focus]))
        if rows.empty:
            col.metric(label, "n/a")
            continue
        now = rows.iloc[-1]
        delta = (None if pd.isna(now["value_year_ago"]) else
                 f"{now['pct_change']:+.1f}% y/y" if kind == "pct" else
                 f"{now['change']:+.1f} pts y/y" if kind == "pts" else
                 f"{'+' if now['change'] >= 0 else '−'}{money_short(abs(now['change']))} y/y")
        col.metric(f"{label} · 12 mo to {now['ref_date']:%b %Y}", fmt(now["value"]), delta,
                   delta_color="normal" if kpi in ("exports_12m", "trade_balance_12m") else "off")

    left, right = st.columns(2)
    with left:
        st.plotly_chart(flows_chart(focus, [("exports_12m", "Exports"), ("imports_12m", "Imports"),
                                            ("trade_balance_12m", "Balance")],
                                    f"{focus}: goods trade with other countries, 12-month totals"),
                        use_container_width=True)
    with right:
        balance = trade_latest["trade_balance_12m"].drop(CANADA, errors="ignore")
        st.plotly_chart(ranked_bar(balance, f"Trade balance by province, 12 months to "
                                   f"{balance['ref_date'].max():%b %Y}", "Exports minus imports",
                                   signed_money, highlight=focus), use_container_width=True)
    left, right = st.columns(2)
    with left:
        exports = trade_latest["exports_12m"].drop(CANADA, errors="ignore")
        frame = pd.DataFrame({"label": exports.index, "Exports": exports["value"].values,
                              "Imports": trade_latest["imports_12m"]["value"].reindex(exports.index).values})
        st.plotly_chart(paired_bar(frame, ["Exports", "Imports"], "Exports and imports by province, "
                                   f"12 months to {exports['ref_date'].max():%b %Y}"), use_container_width=True)
    with right:
        share = trade_latest["exports_us_share"]
        st.plotly_chart(ranked_bar(share.drop(CANADA, errors="ignore"),
                                   f"Share of exports going to the United States, 12 months to "
                                   f"{share['ref_date'].max():%b %Y}", "% of exports", lambda v: f"{v:.0f}%",
                                   canada_value=share["value"].get(CANADA), highlight=focus),
                        use_container_width=True)

    partner_rows = []
    for name in TRADE_PARTNERS:
        totals = {kind: series(kpis, f"partner_{kind}", [CANADA], category=name).tail(12)
                  for kind in ("exports", "imports")}
        partner_rows.append({"label": name, "Exports": totals["exports"]["value"].sum(),
                             "Imports": totals["imports"]["value"].sum()})
    partner_end = series(kpis, "partner_exports", [CANADA], category="All countries")["ref_date"].max()
    st.plotly_chart(paired_bar(pd.DataFrame(partner_rows), ["Exports", "Imports"],
                               f"Canada's biggest trading partners, 12 months to {partner_end:%b %Y}"),
                    use_container_width=True)
    st.caption("Goods only, customs basis, from StatCan table 12-10-0175. Monthly provincial figures aren't "
               "seasonally adjusted, so these are totals over the latest 12 months. Exports include re-exports. "
               "Imports are credited to the province where the importer is recorded, which isn't always where "
               "the goods end up, so provincial imports are less exact than exports. Trading partners: Canada "
               "as a whole, balance of payments basis, seasonally adjusted (table 12-10-0011).")

    st.subheader("Trade between provinces (goods and services)")
    ipx = latest_by_region(kpis, "interprovincial_exports")
    ipm = latest_by_region(kpis, "interprovincial_imports")
    intx = latest_by_region(kpis, "international_exports")
    ip_year = ipx["ref_date"].max()
    left, right = st.columns(2)
    with left:
        frame = pd.DataFrame({"label": ipx.index, "To other provinces": ipx["value"].values,
                              "To other countries": intx["value"].reindex(ipx.index).values})
        st.plotly_chart(paired_bar(frame, ["To other provinces", "To other countries"],
                                   f"Where each province's sales go, {ip_year:%Y}"), use_container_width=True)
    with right:
        ip_balance = ipx[["value", "ref_date"]].assign(value=ipx["value"] - ipm["value"].reindex(ipx.index))
        st.plotly_chart(ranked_bar(ip_balance, f"Trade balance with the rest of Canada, {ip_year:%Y}",
                                   "Sales to minus purchases from other provinces", signed_money,
                                   highlight=focus), use_container_width=True)
    ip_region = "Ontario" if focus == CANADA else focus
    st.plotly_chart(flows_chart(ip_region, [
        ("interprovincial_exports", "Sales to other provinces"),
        ("interprovincial_imports", "Purchases from other provinces"),
        ("international_exports", "Exports to other countries"),
        ("international_imports", "Imports from other countries")],
        f"{ip_region}: trade with the rest of Canada and the world, yearly"), use_container_width=True)
    st.caption(f"Goods and services, current dollars, from StatCan table 36-10-0697 (latest year {ip_year:%Y}; "
               "published about a year later). Sales to other provinces cancel out for Canada as a whole, so "
               "there's no Canada line."
               + (" The trend chart shows Ontario; pick a province as the headline region to see it."
                  if focus == CANADA else ""))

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

with job_market_tab:
    job_files = load_jobs(os.path.getmtime(JOBS_PATH) if os.path.exists(JOBS_PATH) else 0)
    if job_files is None:
        st.info("No job market data yet. Run `python build_jobs.py` in the project folder.")
    else:
        job_data, job_forecast, job_outlook, job_accuracy = job_files
        on_jobs = job_data[job_data["geo"] == "Ontario"]
        total = on_jobs[on_jobs["level"] == "total"].set_index("ref_date").sort_index()
        total_outlook = job_outlook[job_outlook["level"] == "total"].iloc[0]
        quarter = total.index[-1]
        year_ago = total.loc[quarter - pd.DateOffset(years=1)] if (
            quarter - pd.DateOffset(years=1)) in total.index else None

        st.markdown("**Ontario job openings and offered wages by occupation**")
        k1, k2, k3, k4 = st.columns(4)
        q_label = f"Q{quarter.quarter} {quarter:%Y}"
        k1.metric(f"Job vacancies · {q_label}", people(total.loc[quarter, "vacancies"]),
                  None if year_ago is None else
                  f"{(total.loc[quarter, 'vacancies'] / year_ago['vacancies'] - 1) * 100:+.1f}% y/y",
                  help="Jobs employers were actively trying to fill, average over the quarter.")
        k2.metric(f"Offered wage · {q_label}", f"${total.loc[quarter, 'wage']:.2f}/h",
                  None if year_ago is None else
                  f"{(total.loc[quarter, 'wage'] / year_ago['wage'] - 1) * 100:+.1f}% y/y",
                  help="Average hourly wage offered for vacant positions.")
        k3.metric("Vacancies, past 4 quarters", people(total_outlook["vacancies_past_year"]),
                  f"{total_outlook['change_past_year_pct']:+.1f}% vs year before")
        k4.metric("Forecast, next 4 quarters", people(total_outlook["vacancies_next_year"]),
                  f"{total_outlook['growth_next_year_pct']:+.1f}% vs past 4 quarters",
                  help=f"Model: {job_accuracy['champion_label']}.")

        detail = st.radio("Occupation groups", ["Broad categories (10)", "Major groups (about 45)"],
                          horizontal=True, key="job_detail")
        level = "broad" if detail.startswith("Broad") else "major"
        groups = job_outlook[job_outlook["level"] == level].copy()

        # Which fields are growing: forecast change in openings over the next 4 quarters.
        groups = groups.sort_values("growth_next_year_pct")
        colours = ["#2ca02c" if v > 0 else "#d62728" for v in groups["growth_next_year_pct"]]
        fig = go.Figure(go.Bar(
            x=groups["growth_next_year_pct"], y=groups["occupation"], orientation="h",
            marker_color=colours, text=groups["growth_next_year_pct"].map(lambda v: f"{v:+.1f}%"),
            textposition="auto", cliponaxis=False,
            customdata=groups[["change_past_year_pct", "vacancies_past_year"]],
            hovertemplate="%{y}<br>Forecast, next 4 quarters: %{x:+.1f}%"
                          "<br>Past 4 quarters vs the 4 before: %{customdata[0]:+.1f}%"
                          "<br>Vacancies, past 4 quarters: %{customdata[1]:,.0f}<extra></extra>"))
        fig.update_layout(title="Which fields are growing? Forecast change in job openings, "
                                "next 4 quarters vs the past 4",
                          xaxis_title="% change in vacancies", showlegend=False,
                          height=max(320, 30 * len(groups) + 90), margin=dict(t=50, b=10, r=40))
        st.plotly_chart(fig, use_container_width=True)

        table = groups.sort_values("growth_next_year_pct", ascending=False)[[
            "occupation", "vacancies_past_year", "change_past_year_pct",
            "growth_next_year_pct", "wage_latest", "wage_change_pct"]]
        table.columns = ["Occupation", "Vacancies, past 4 quarters", "Change vs year before",
                         "Forecast change, next 4 quarters", "Offered wage ($/h)",
                         "Wage change, 1 year"]
        st.dataframe(table, hide_index=True, use_container_width=True, column_config={
            "Vacancies, past 4 quarters": st.column_config.NumberColumn(format="localized"),
            "Change vs year before": st.column_config.NumberColumn(format="%+.1f%%"),
            "Forecast change, next 4 quarters": st.column_config.NumberColumn(format="%+.1f%%"),
            "Offered wage ($/h)": st.column_config.NumberColumn(format="$%.2f"),
            "Wage change, 1 year": st.column_config.NumberColumn(format="%+.1f%%"),
        })

        # Trend and forecast for one occupation (or all occupations).
        names = ["Total, all occupations"] + groups.sort_values(
            "vacancies_past_year", ascending=False)["occupation"].tolist()
        chosen = st.selectbox("Occupation for the trend charts", names, key="job_occupation")
        history = on_jobs[on_jobs["occupation"] == chosen].sort_values("ref_date")
        ahead = job_forecast[job_forecast["occupation"] == chosen].sort_values("ref_date")
        left, right = st.columns(2)
        with left:
            fig = go.Figure()
            fig.add_scatter(x=ahead["ref_date"].tolist() + ahead["ref_date"].tolist()[::-1],
                            y=ahead["high"].tolist() + ahead["low"].tolist()[::-1],
                            fill="toself", fillcolor="rgba(31,119,180,0.18)", line=dict(width=0),
                            name="80% range", hoverinfo="skip")
            fig.add_scatter(x=history["ref_date"], y=history["vacancies"], name="Vacancies",
                            mode="lines+markers", line=dict(color="#1f77b4"),
                            hovertemplate="%{y:,.0f}")
            if not ahead.empty and not history.empty:
                joined = pd.concat([history[["ref_date"]].assign(forecast=history["vacancies"]).tail(1),
                                    ahead[["ref_date", "forecast"]]])
                fig.add_scatter(x=joined["ref_date"], y=joined["forecast"], name="Forecast",
                                mode="lines+markers", line=dict(color="#1f77b4", dash="dash"),
                                hovertemplate="%{y:,.0f}")
            fig.update_layout(title=f"Job vacancies: {chosen}", yaxis_title="Vacancies",
                              hovermode="x unified", legend=dict(orientation="h", y=-0.15),
                              margin=dict(t=50, b=10))
            fig.update_yaxes(tickformat=",.0f", rangemode="tozero")
            st.plotly_chart(fig, use_container_width=True)
        with right:
            fig = px.line(history, x="ref_date", y="wage", markers=True,
                          labels={"ref_date": "", "wage": "$ per hour"},
                          title=f"Average offered hourly wage: {chosen}")
            fig.update_traces(hovertemplate="$%{y:.2f}")
            fig.update_layout(margin=dict(t=50, b=10))
            st.plotly_chart(fig, use_container_width=True)

        with st.expander("How the forecast works and how accurate it is"):
            periods = job_accuracy["periods"]
            st.markdown(
                f"The forecast uses **{job_accuracy['champion_label'].lower()}**. Each model was "
                "tested on quarters it hadn't seen: from each test quarter it forecast the next "
                "1 to 4 quarters, and those forecasts were compared with what StatCan later "
                "published. A model is used instead of the baseline (the same quarter last year) "
                "only if it beats it in all three test periods. The error is the WAPE: the "
                "forecasts' total miss as a % of actual vacancies, over the 10 broad categories "
                "(lower is better).")
            scores = job_accuracy["scores_broad"]
            rows = [{"Model": job_accuracy["models"][m],
                     **{f"{periods[p]['label']} ({periods[p]['origins'][0][:4]}–{periods[p]['origins'][1][:4]})":
                        scores[p][m]["wape"] for p in periods},
                     "Average": job_accuracy["mean_wape_broad"][m]}
                    for m in job_accuracy["models"]]
            st.dataframe(pd.DataFrame(rows).sort_values("Average"), hide_index=True,
                         use_container_width=True,
                         column_config={c: st.column_config.NumberColumn(format="%.1f%%")
                                        for c in rows[0] if c != "Model"})
            st.caption("The shaded band on the trend chart is an 80% range taken from the "
                       "model's own misses on held-out quarters since 2020.")

        sources_note = ""
        jobs_sources_path = os.path.join(CLEAN_DIR, "jobs_sources.json")
        if os.path.exists(jobs_sources_path):
            with open(jobs_sources_path, encoding="utf-8") as f:
                release = next(iter(json.load(f).values()))["release_time"].replace("T", " ")
            sources_note = f" Released {release}."
        st.caption("Statistics Canada, Job Vacancy and Wage Survey, table 14-10-0444-01, "
                   "quarterly, not seasonally adjusted, occupations by NOC 2021. The survey "
                   "skipped the second and third quarters of 2020. Small groups can have "
                   "quarters StatCan doesn't publish." + sources_note)

with data_tab:
    all_kpis = sorted(kpis["kpi"].unique())
    chosen = st.multiselect("KPIs", all_kpis, default=[k for k in all_kpis if k != "employment"],
                            help="Employment has a row per industry, so it's off by default.")
    rows = view[view["kpi"].isin(chosen) & view["geo"].isin([focus] + compare)]
    st.caption(f"{len(rows):,} rows for {focus}"
               + (f" and {len(compare)} compared regions" if compare else "")
               + f", {years[0]}–{years[1]}.")
    st.dataframe(rows, use_container_width=True, hide_index=True,
                 column_config={"ref_date": st.column_config.DateColumn("ref_date")})
    st.download_button("Download as CSV", rows.to_csv(index=False).encode("utf-8"),
                       file_name="canada_kpis.csv", mime="text/csv")
