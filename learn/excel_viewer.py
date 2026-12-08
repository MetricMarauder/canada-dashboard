import json
import os

import pandas as pd
import streamlit as st

project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
catalog_path = os.path.join(project_dir, "data", "datasets.json")
with open(catalog_path, encoding="utf-8") as catalog_file:
    datasets = json.load(catalog_file)

st.title("StatCan table viewer")

selected = st.selectbox(
    "Choose a dataset",
    datasets,
    format_func=lambda dataset: dataset["title"],
)

csv_path = os.path.join(project_dir, selected["csv_path"])
df = pd.read_csv(csv_path, low_memory=False)

st.caption(f"{len(df):,} rows · {len(df.columns)} columns")
st.dataframe(df, use_container_width=True, height=1000, width=1200)