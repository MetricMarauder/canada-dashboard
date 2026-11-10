"""Streamlit workflow for finding, downloading, preparing, and browsing StatCan data."""
from config import add_tracked_table, load_tracked_tables
from analyse import rank_categories, trend_forecast
import json
import os
import re
from zipfile import BadZipFile, ZipFile

import pandas as pd
import requests
import streamlit as st

from analysis import clean
from config import add_tracked_table
from pid_search import search_pids
from tableTracker import CATALOG_PATH, PROJECT_DIR, discover_datasets, save_catalog

DATA_DIR = os.path.join(PROJECT_DIR, "data")
CLEAN_DIR = os.path.join(DATA_DIR, "clean")

st.set_page_config(page_title="StatCan Data Workflow", layout="wide")


def load_catalog():
    if not os.path.exists(CATALOG_PATH):
        return []

    with open(CATALOG_PATH, encoding="utf-8") as catalog_file:
        return json.load(catalog_file)


def safe_dataset_name(value):
    name = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip().lower()).strip("_")
    return name


def download_dataset(name, pid):
    if not pid.isdigit():
        raise ValueError(f"Invalid StatCan product ID: {pid}")

    dataset_dir = os.path.join(DATA_DIR, name)
    content_dir = os.path.join(dataset_dir, "content")
    os.makedirs(content_dir, exist_ok=True)

    api_url = (
        "https://www150.statcan.gc.ca/t1/wds/rest/"
        f"getFullTableDownloadCSV/{pid}/en"
    )
    response = requests.get(api_url, timeout=30)
    response.raise_for_status()
    download_url = response.json()["object"]

    response = requests.get(download_url, timeout=120)
    response.raise_for_status()

    zip_path = os.path.join(dataset_dir, f"{pid}.zip")
    with open(zip_path, "wb") as zip_file:
        zip_file.write(response.content)

    with ZipFile(zip_path) as archive:
        for member in archive.infolist():
            if member.is_dir() or os.path.basename(member.filename) != member.filename:
                continue
            if member.filename.lower().endswith(".csv"):
                archive.extract(member, content_dir)

    csv_path = os.path.join(content_dir, f"{pid}.csv")
    if not os.path.isfile(csv_path):
        raise FileNotFoundError(f"StatCan download did not contain {pid}.csv")

    return pd.read_csv(csv_path, low_memory=False)


def prepare_dataset(name, pid, raw_df):
    cleaned_df = clean(raw_df, verbose=False)
    if cleaned_df.empty:
        raise ValueError("The cleaned dataset is empty; no output was saved.")

    os.makedirs(CLEAN_DIR, exist_ok=True)
    output_path = os.path.join(CLEAN_DIR, f"{name}.parquet")
    cleaned_df.to_parquet(output_path, index=False)
    add_tracked_table(name, pid)
    return cleaned_df, output_path


def show_dataset_result(name, cleaned_df, output_path):
    st.success(
        f"Pipeline complete for **{name}**: {len(cleaned_df):,} cleaned rows "
        f"saved to `{os.path.relpath(output_path, PROJECT_DIR)}` and added "
        "to tracked tables."
    )
    st.dataframe(cleaned_df.head(100), use_container_width=True)


def render_search_and_process():
    st.header("Find and process a Statistics Canada table")
    st.caption(
        "Search, download, update the local catalog, clean the data, save a "
        "Parquet file, and register it for the dashboard in one action."
    )

    with st.form("search_form"):
        keyword = st.text_input("Search StatCan tables")
        search_clicked = st.form_submit_button("Search")

    if search_clicked:
        if not keyword.strip():
            st.warning("Enter a search term.")
            st.session_state.pop("search_results", None)
        else:
            try:
                with st.spinner("Searching the StatCan catalogue..."):
                    results = search_pids(keyword.strip(), max_results=100)
                st.session_state["search_results"] = results
            except requests.RequestException as error:
                st.error(f"Could not search the StatCan catalogue: {error}")
            except (KeyError, ValueError) as error:
                st.error(f"StatCan returned an unexpected search response: {error}")

    results = st.session_state.get("search_results")
    if results is None:
        return
    if results.empty:
        st.info("No matching tables found.")
        return

    st.dataframe(
        results[["pid", "title", "frequency", "release_date"]],
        hide_index=True,
        use_container_width=True,
    )

    choices = results.to_dict("records")
    selected = st.selectbox(
        "Choose a table",
        choices,
        format_func=lambda item: f"{item['title']} (PID {item['pid']})",
    )
    default_name = safe_dataset_name(selected["title"])
    with st.form(f"process_form_{selected['pid']}"):
        name = st.text_input(
            "Dataset name",
            value=default_name,
            key=f"dataset_name_{selected['pid']}",
        )
        process_clicked = st.form_submit_button("Download and process")

    if process_clicked:
        normalized_name = safe_dataset_name(name)
        if not normalized_name:
            st.error("Enter a dataset name containing letters or numbers.")
            return

        try:
            with st.spinner("Downloading and preparing the dataset..."):
                raw_df = download_dataset(normalized_name, str(selected["pid"]))
                catalog = discover_datasets()
                save_catalog(catalog)
                cleaned_df, output_path = prepare_dataset(
                    normalized_name,
                    str(selected["pid"]),
                    raw_df,
                )
            st.session_state["last_processed"] = (
                normalized_name,
                cleaned_df,
                output_path,
            )
        except requests.RequestException as error:
            st.error(f"Download failed: {error}")
        except BadZipFile as error:
            st.error(f"StatCan returned an invalid ZIP download: {error}")
        except (FileNotFoundError, OSError, pd.errors.ParserError) as error:
            st.error(f"Could not read or save the downloaded dataset: {error}")
        except (KeyError, ValueError) as error:
            st.error(f"Could not process the dataset: {error}")

    last_processed = st.session_state.get("last_processed")
    if last_processed:
        show_dataset_result(*last_processed)


def render_local_datasets():
    st.header("Browse local datasets")

    if st.button("Refresh catalog"):
        try:
            catalog = discover_datasets()
            save_catalog(catalog)
            st.success(f"Catalog refreshed: {len(catalog)} datasets found.")
        except (OSError, KeyError, pd.errors.ParserError) as error:
            st.error(f"Could not refresh the catalog: {error}")
            return

    try:
        datasets = load_catalog()
    except (OSError, json.JSONDecodeError) as error:
        st.error(f"Could not load the dataset catalog: {error}")
        return

    if not datasets:
        st.info("No downloaded datasets found. Search and download one first.")
        return

    selected = st.selectbox(
        "Choose a downloaded dataset",
        datasets,
        format_func=lambda dataset: dataset["title"],
    )
    csv_path = os.path.join(PROJECT_DIR, selected["csv_path"])

    try:
        raw_df = pd.read_csv(csv_path, low_memory=False)
    except (OSError, pd.errors.ParserError, UnicodeError) as error:
        st.error(f"Could not read `{selected['csv_path']}`: {error}")
        return

    st.caption(f"{len(raw_df):,} rows · {len(raw_df.columns)} columns")
    st.dataframe(raw_df.head(100), use_container_width=True)

    if st.button("Prepare existing dataset", key=f"prepare_{selected['pid']}"):
        try:
            with st.spinner("Cleaning and saving the dataset..."):
                cleaned_df, output_path = prepare_dataset(
                    selected["name"],
                    str(selected["pid"]),
                    raw_df,
                )
            st.session_state["last_processed"] = (
                selected["name"],
                cleaned_df,
                output_path,
            )
            st.success(f"Prepared and tracked **{selected['name']}**.")
        except (OSError, KeyError, ValueError) as error:
            st.error(f"Could not prepare the dataset: {error}")

    last_processed = st.session_state.get("last_processed")
    if last_processed:
        show_dataset_result(*last_processed)

def render_analysis():
    st.header("Analyze a prepared dataset")

    tracked_tables = load_tracked_tables()
    if not tracked_tables:
        st.info("Process a dataset first.")
        return

    name = st.selectbox("Choose a dataset", list(tracked_tables))
    path = os.path.join(CLEAN_DIR, f"{name}.parquet")

    if not os.path.exists(path):
        st.info("This dataset has not been prepared yet.")
        return

    df = pd.read_parquet(path)
    ranking = rank_categories(df)

    if ranking.empty:
        st.warning("No suitable dimensions found for analysis.")
        return

    st.subheader("Dimensions ranked by variation")
    st.dataframe(ranking, use_container_width=True)

    dimension = st.selectbox(
        "Choose a dimension for trend analysis",
        ranking["column"].tolist(),
    )
    st.dataframe(trend_forecast(df, dimension), use_container_width=True)

def main():
    st.title("Canadian Statistics Data Workflow")
    search_tab, local_tab, analysis_tab = st.tabs(
        ["Search & process", "Local datasets", "Analysis"]
    )

    with search_tab:
        render_search_and_process()
    with local_tab:
        render_local_datasets()
    with analysis_tab:
        render_analysis()

if __name__ == "__main__":
    main()
