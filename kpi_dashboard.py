"""
Economic KPI dashboards for Canada and the United States, as one Streamlit app.

Run from the project folder:
    streamlit run kpi_dashboard.py

Pick the country in the sidebar. Each page is its own script:
    canada_dashboard.py   Canada and its provinces and territories (StatCan, build_kpis.py)
    us_dashboard.py       the United States and its states (FRED, build_us_kpis.py)
"""

import streamlit as st

page = st.navigation([
    st.Page("canada_dashboard.py", title="Canada", icon="🍁", default=True),
    st.Page("us_dashboard.py", title="United States", icon="🇺🇸", url_path="united-states"),
])
page.run()
