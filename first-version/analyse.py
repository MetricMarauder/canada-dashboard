"""
Statistical analysis for cleaned StatCan panel data.
Ranks which dimension (industry, age group, geography, etc.) drives the
biggest differences in the metric, and fits a per-category trend + simple
forward-looking forecast for the top-ranked dimension.

Expects a dataframe already produced by clean.py (analysis.py's clean()),
i.e. snake_case columns including 'ref_date' (datetime) and 'true_value'.
"""

import pandas as pd
import numpy as np
from scipy import stats
import plotly.express as px


def strip_totals(df, col):
    """Remove StatCan aggregate rows (e.g. 'All industries', 'Total, all ages')."""
    mask = df[col].astype(str).str.match(r'^(All|Total|Canada)\b', case=False)
    return df[~mask]


def rank_categories(df, target_col='true_value', date_col='ref_date'):
    """
    Rank categorical (dimension) columns by ANOVA F-statistic: which
    dimension explains the most variation in target_col.

    Aggregates to one value per (category, date) before testing, to avoid
    treating repeated time-series rows for the same category as independent
    samples (pseudo-replication).
    """
    ignore_cols = [target_col, date_col, 'value', 'status', 'scalar_factor']
    categorical_cols = [
        c for c in df.select_dtypes(include=['object', 'category']).columns
        if c not in ignore_cols and 1 < df[c].nunique() < 50
    ]

    results = []
    for col in categorical_cols:
        clean_df = strip_totals(df, col)
        grouped = clean_df.groupby([col, date_col])[target_col].mean().reset_index()
        groups = [g[target_col].values for _, g in grouped.groupby(col)]
        groups = [g for g in groups if len(g) > 1]
        if len(groups) > 1:
            f_val, p_val = stats.f_oneway(*groups)
            results.append({
                'column': col,
                'f_statistic': f_val,
                'p_value': p_val,
                'unique_categories': df[col].nunique()
            })

    return pd.DataFrame(results).sort_values('f_statistic', ascending=False).reset_index(drop=True)


def trend_forecast(df, dimension_col, target_col='true_value', date_col='ref_date',
                    forecast_periods=3, min_points=3):
    """
    Fit a linear trend per category within dimension_col and produce a
    simple forward-looking forecast.

    Returns a dataframe with, per category: direction, slope, r_squared,
    p_value (is the trend statistically real), last actual value, and a
    forecast value `forecast_periods` steps beyond the last observation.
    """
    trend_df = strip_totals(df, dimension_col)
    trend_df = trend_df.groupby([dimension_col, date_col])[target_col].mean().reset_index()
    trend_df = trend_df.sort_values(date_col)

    rows = []
    for cat, g in trend_df.groupby(dimension_col):
        if len(g) < min_points:
            continue

        x = (g[date_col] - g[date_col].min()).dt.days.values.astype(float)
        y = g[target_col].values
        slope, intercept, r_value, p_value, std_err = stats.linregress(x, y)

        direction = 'Rising' if slope > 0 else 'Falling' if slope < 0 else 'Flat'
        avg_gap = np.diff(x).mean() if len(x) > 1 else 365
        future_x = x[-1] + avg_gap * forecast_periods
        forecast_value = slope * future_x + intercept

        rows.append({
            dimension_col: cat,
            'direction': direction,
            'slope_per_day': slope,
            'r_squared': r_value ** 2,
            'p_value': p_value,
            'significant_trend': p_value < 0.05,
            'last_actual': y[-1],
            f'forecast_+{forecast_periods}_periods': forecast_value
        })

    return pd.DataFrame(rows).sort_values('p_value').reset_index(drop=True)


def analyse(df, target_col='true_value', date_col='ref_date', forecast_periods=3,
            show_plots=True, verbose=True):
    """
    Full EDA pipeline: rank dimensions by impact, fit trend/forecast on the
    top dimension, optionally render Plotly charts.

    Returns
    -------
    dict with keys: 'anova_ranking', 'trend_forecast', 'top_dimension'
    """
    if verbose:
        print("=" * 70)
        print("STATISTICAL & VISUAL ANALYSIS REPORT")
        print("=" * 70)
        print("\n[1/3] Ranking dimensions by impact on " + target_col + "...")

    anova_df = rank_categories(df, target_col=target_col, date_col=date_col)

    if anova_df.empty:
        if verbose:
            print("No valid categorical columns found for analysis.")
        return {'anova_ranking': anova_df, 'trend_forecast': pd.DataFrame(), 'top_dimension': None}

    if verbose:
        print(anova_df.to_string(index=False))

    top_dim = anova_df.iloc[0]['column']

    if verbose:
        print(f"\n[2/3] Fitting trends per category in '{top_dim}'...")

    forecast_df = trend_forecast(
        df, top_dim, target_col=target_col, date_col=date_col,
        forecast_periods=forecast_periods
    )

    if verbose:
        print(forecast_df.to_string(index=False))
        print("\n[3/3] Rendering charts..." if show_plots else "\nSkipping plots (show_plots=False)")

    if show_plots:
        trend_data = strip_totals(df, top_dim).groupby(
            [top_dim, date_col]
        )[target_col].mean().reset_index()

        fig_time = px.line(
            trend_data, x=date_col, y=target_col, color=top_dim,
            title=f"Time Series Trend: {target_col} by {top_dim}",
            template="plotly_white"
        )
        fig_time.update_layout(hovermode="x unified")
        fig_time.show()

        forecast_col = f'forecast_+{forecast_periods}_periods'
        if not forecast_df.empty:
            fig_bar = px.bar(
                forecast_df, x=top_dim, y=forecast_col, color='direction',
                title=f"Projected {target_col} in {forecast_periods} periods, by {top_dim}",
                template="plotly_white"
            )
            fig_bar.show()

    if verbose:
        print("\n✓ Analysis complete!")

    return {'anova_ranking': anova_df, 'trend_forecast': forecast_df, 'top_dimension': top_dim}
