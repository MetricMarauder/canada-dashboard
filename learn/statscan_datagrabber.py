import requests
import pandas as pd
import numpy as np
import os
from zipfile import ZipFile
import streamlit as st
from tableTracker import discover_datasets, save_catalog


def pid_search(keyword, max_results):
    """ Search for Statistics Canada datasets based on a keyword."""
    url=f"https://www150.statcan.gc.ca/t1/wds/rest/getAllCubesListLite"
    print(f"Searching for datasets with keyword: '{keyword}'...")
    response=requests.get(url)
    response.raise_for_status()
    tables=response.json()
    matches=[
        {
            "pid": str(t['productId']),
            "title": t['cubeTitleEn'],
            'release_date': t.get('releaseTime','N/A'),
            'frequency': t.get('frequencyCode', 'N/A')
        }
         for t in tables
                if keyword.lower() in t['cubeTitleEn'].lower() and "inactive" not in t['cubeTitleEn'].lower()
    ]
    if not matches:
        print("No datasets found.")
        return pd.DataFrame()
    return pd.DataFrame(matches).head(max_results)


def data_grabber(name, pid):
    base_url=f"https://www150.statcan.gc.ca/t1/wds/rest/getFullTableDownloadCSV/{pid}/en"
    base_path=os.path.join("data",name)
    contentpath=os.path.join(base_path,"content")
    os.makedirs(contentpath, exist_ok=True)
    try:
        getdata=requests.get(base_url, timeout=30)
        getdata.raise_for_status()
        getdatajson=getdata.json()
        download_url=getdatajson['object']
    except Exception as e:
        print("\n Could not retrieve download\n")
        return pd.Dataframe()
    try:
        r=requests.get(download_url,timeout=120)
        r.raise_for_status()

        zip_path= os.path.join(base_path,f"{pid}.zip")
        with open(zip_path,"wb") as f:
            f.write(r.content)
        with ZipFile(zip_path,"r") as z:
            z.extractall(contentpath)

    except Exception:
        print("Download failed")
        return pd.Dataframe()

    csv_path=os.path.join(contentpath,f"{pid}.csv")
    if not os.path.exists(csv_path):
        print("\n CSV not found")
        return pd.Dataframe
    try:

        df = pd.read_csv(csv_path, low_memory=False)

        print(f"✓ Downloaded {name}")

        return df

    except Exception as e:

        print(e)
        return pd.DataFrame()
def run_app():
    st.title("Statistics Canada dataset search")

    # Search runs only when the button is pressed.
    with st.form("search_form"):
        keyword = st.text_input("Search for a dataset")
        search_clicked = st.form_submit_button("Search")

    if search_clicked:
        if keyword.strip():
            st.session_state["results"] = pid_search(
                keyword.strip(),
                max_results=1000
            )
        else:
            st.session_state.pop("results", None)
            st.warning("Enter a search term.")

    results = st.session_state.get("results")

    if results is None:
        return

    if results.empty:
        st.info("No matching datasets found.")
        return

    st.write("Click a row to select a dataset.")

    event = st.dataframe(
        results[["pid", "title", "frequency"]],
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )

    if event.selection.rows:
        row_number = event.selection.rows[0]
        selected = results.iloc[row_number]

        st.write(f"Selected: **{selected['title']}**")

        default_name = (
            str(selected["title"])
            .lower()
            .replace(",", "")
            .replace("/", "_")
            .replace(" ", "_")
        )
        name = st.text_input(
            "Name for this dataset",
            value=default_name,
            key=f"dataset_name_{row_number}",
        )

        if st.button("Download selected dataset"):
            df = data_grabber(name.strip(), str(selected["pid"]))

            if df is not None and not df.empty:
                st.success("Download complete.")
                st.dataframe(df.head())
                save_catalog(discover_datasets())
            else:
                st.error("The download did not return any data.")

if __name__ == "__main__":
    run_app()
