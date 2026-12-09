import os
import pandas as pd
import json




PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT_DIR, "data")
CATALOG_PATH = os.path.join(DATA_DIR, "datasets.json")

def discover_datasets():
    datasets = []

    for root, _, files in os.walk(DATA_DIR):
        if os.path.basename(root) != "content":
            continue

        metadata_files = [
            filename for filename in files
            if filename.endswith("_MetaData.csv")
        ]

        for metadata_file in metadata_files:
            metadata_path = os.path.join(root, metadata_file)
            metadata = pd.read_csv(
                metadata_path,
                nrows=1,
                encoding="utf-8-sig",
                index_col=False,
            )

            if metadata.empty:
                continue

            pid = str(metadata.loc[0, "Product Id"]).strip()
            title = str(metadata.loc[0, "Cube Title"]).strip()
            csv_filename = f"{pid}.csv"
            csv_path = os.path.join(root, csv_filename)

            if not os.path.isfile(csv_path):
                print(f"Skipping {metadata_path}: data CSV not found")
                continue

            table_name = os.path.basename(os.path.dirname(root))

            datasets.append({
                "name": table_name,
                "title": title,
                "pid": pid,
                "csv_path": os.path.relpath(csv_path, PROJECT_DIR),
            })

    return datasets

def save_catalog(datasets):
    os.makedirs(DATA_DIR, exist_ok=True)

    with open(CATALOG_PATH, "w", encoding="utf-8") as catalog_file:
        json.dump(datasets, catalog_file, indent=2, ensure_ascii=False)

    print(f"Saved {len(datasets)} datasets to {CATALOG_PATH}")

if __name__ == "__main__":
    datasets = discover_datasets()
    save_catalog(datasets)