import json
import os
import sys

import janitor
import pandas as pd
from skimpy import skim


PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT_DIR, "data")
CATALOG_PATH = os.path.join(DATA_DIR, "datasets.json")
CLEAN_DIR = os.path.join(DATA_DIR, "clean")


def load_available_datasets(search_term):
    with open(CATALOG_PATH, encoding="utf-8") as catalog_file:
        datasets = json.load(catalog_file)

    matches = [
        dataset for dataset in datasets
        if search_term.casefold() in dataset["name"].casefold()
    ]

    if not matches:
        print(f"No datasets match '{search_term}'.")
        return None

    print("Matching datasets:")
    for index, dataset in enumerate(matches):
        print(f"{index}: {dataset['name']} — {dataset['title']}")

    try:
        choice = int(input("Select a dataset number: "))
        dataset = matches[choice]
    except (ValueError, IndexError):
        print("Invalid selection.")
        return None

    csv_path = os.path.join(PROJECT_DIR, dataset["csv_path"])
    print(f"Loading {dataset['title']}")
    return pd.read_csv(csv_path, low_memory=False)


def clean(df):
    df["VALUE"] = pd.to_numeric(df["VALUE"], errors="coerce")
    df["SCALAR_ID"] = (
        pd.to_numeric(df["SCALAR_ID"], errors="coerce")
        .fillna(0)
        .astype(int)
    )
    df["VALUE"] = df["VALUE"] * (10 ** df["SCALAR_ID"])
    df = df.drop(columns=["SCALAR_ID", "SCALAR_FACTOR"])

    def parse_ref_date(value):
        value = str(value).strip()

        if len(value) == 4 and value.isdigit():
            return pd.Timestamp(value)

        if "-Q" in value:
            return pd.Period(value, freq="Q").start_time

        return pd.to_datetime(value, errors="coerce")

    df["REF_DATE"] = df["REF_DATE"].apply(parse_ref_date)

    df = df.clean_names().remove_empty().reset_index(drop=True)
    skim(df)
    return df


def prepare_dataset(name):
    df = load_available_datasets(name)
    if df is None:
        return False

    df = clean(df)

    os.makedirs(CLEAN_DIR, exist_ok=True)
    output_path = os.path.join(CLEAN_DIR, f"{name}.parquet")
    df.to_parquet(output_path, index=False)

    print(f"Saved cleaned data to {output_path}")
    return True


if __name__ == "__main__":
    name = (
        sys.argv[1]
        if len(sys.argv) > 1
        else input("Enter a dataset search term: ").strip()
    )
    if not name:
        print("A dataset search term is required.")
        raise SystemExit(1)
    if not prepare_dataset(name):
        raise SystemExit(1)
