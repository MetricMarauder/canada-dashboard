"""
Canadian Economy Dashboard
Reads cleaned StatCan tables from data/clean/*.parquet (produced by
pipeline.py) and shows KPI cards + trend charts per tracked table, with
an on-demand deep-dive using analyse.py's ANOVA + trend/forecast logic.

Run with: streamlit run dashboard.py
"""

import os
import pandas as pd
import streamlit as st
import plotly.express as px

from config import load_tracked_tables, get_table_metadata
from analyse import rank_categories, trend_forecast, strip_totals

CLEAN_DIR = os.path.join("data", "clean")

st.set_page_config(page_title="Canadian Economy Dashboard", layout="wide")


@st.cache_data
def load_clean_table(name):
    path = os.path.join(CLEAN_DIR, f"{name}.parquet")
    if not os.path.exists(path):
        return None
    return pd.read_parquet(path)


def render_kpi_card(name, df, meta):
    """Show latest overall value + direction vs prior period for one table."""
    dim_col = meta["dimension_col"]
    label = meta["kpi_label"]
    unit = meta["unit"]

    overall = df.groupby("ref_date")["true_value"].mean().sort_index()
    if len(overall) < 2:
        st.metric(label, "Not enough data")
        return

    latest = overall.iloc[-1]
    prior = overall.iloc[-2]
    delta = latest - prior
    delta_pct = (delta / prior * 100) if prior != 0 else 0

    display_val = f"{unit}{latest:,.1f}" if unit == "$" else f"{latest:,.1f}{unit}"
    st.metric(
        label=label,
        value=display_val,
        delta=f"{delta_pct:+.1f}% vs prior period"
    )

    fig = px.line(
        overall.reset_index(), x="ref_date", y="true_value",
        template="plotly_white", height=200
    )
    fig.update_layout(margin=dict(l=0, r=0, t=10, b=0), showlegend=False)
    fig.update_yaxes(title=None)
    fig.update_xaxes(title=None)
    st.plotly_chart(fig, use_container_width=True)


def render_overview_tab(tracked_tables):
    st.header("Key Economic Indicators")

    if not tracked_tables:
        st.info("No tables tracked yet. Run `add_table.py` to start tracking one, "
                "then `pipeline.py` to fetch data.")
        return

    cols = st.columns(min(3, len(tracked_tables)))

    for i, name in enumerate(tracked_tables):
        df = load_clean_table(name)
        meta = get_table_metadata(name)

        with cols[i % len(cols)]:
            st.subheader(meta["kpi_label"])
            if df is None or df.empty:
                st.warning(f"No data yet for '{name}'. Run pipeline.py.")
                continue
            render_kpi_card(name, df, meta)


def render_deep_dive_tab(tracked_tables):
    st.header("Deep Dive")

    if not tracked_tables:
        st.info("No tables tracked yet.")
        return

    table_name = st.selectbox("Choose a dataset", options=list(tracked_tables.keys()))
    df = load_clean_table(table_name)
    meta = get_table_metadata(table_name)

    if df is None or df.empty:
        st.warning(f"No data yet for '{table_name}'. Run pipeline.py.")
        return

    if st.button("Run analysis"):
        with st.spinner("Ranking dimensions and fitting trends..."):
            anova_df = rank_categories(df)

        if anova_df.empty:
            st.warning("No suitable categorical columns found for analysis.")
            return

        st.subheader("Which dimension explains the most variation?")
        st.dataframe(anova_df, use_container_width=True)

        top_dim = meta["dimension_col"] or anova_df.iloc[0]["column"]
        st.subheader(f"Trend & forecast by '{top_dim}'")

        forecast_df = trend_forecast(df, top_dim)
        st.dataframe(forecast_df, use_container_width=True)

        trend_data = strip_totals(df, top_dim).groupby(
            [top_dim, "ref_date"]
        )["true_value"].mean().reset_index()

        fig = px.line(
            trend_data, x="ref_date", y="true_value", color=top_dim,
            template="plotly_white", title=f"true_value over time by {top_dim}"
        )
        st.plotly_chart(fig, use_container_width=True)


def main():
    st.title("🇨🇦 Canadian Economy Dashboard")
    tracked_tables = load_tracked_tables()

    tab1, tab2 = st.tabs(["Overview", "Deep Dive"])
    with tab1:
        render_overview_tab(tracked_tables)
    with tab2:
        render_deep_dive_tab(tracked_tables)


if __name__ == "__main__":
    main()
