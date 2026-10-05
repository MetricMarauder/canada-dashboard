import os
import requests
import pandas as pd
from zipfile import ZipFile
from pid_search import search_pids


# ────────────────────────────────────────────────────────────────
# Search and select a Statistics Canada table
# ────────────────────────────────────────────────────────────────

def pick_pid():
    """
    Search StatCan tables and allow the user to choose one.

    Returns
    -------
    tuple(str, str)
        (dataset_name, pid)

    or

    (None, None) if the user cancels.
    """

    while True:

        keyword = input("\nEnter a search term (or 'q' to quit): ").strip()

        if keyword.lower() == "q":
            return None, None

        if not keyword:
            print("Search term cannot be empty.")
            continue

        results = search_pids(keyword, max_results=100)

        if results.empty:
            print("\nNo matching datasets found.")
            continue

        pd.set_option("display.max_colwidth", None)

        print("\nResults\n")
        print(
            results[["pid", "title", "frequency"]]
            .reset_index(drop=True)
            .to_string(index=True)
        )

        while True:

            choice = input(
                "\nChoose a row number ('s' = search again, 'q' = quit): "
            ).strip().lower()

            if choice == "s":
                break

            if choice == "q":
                return None, None

            try:

                idx = int(choice)

                if idx < 0 or idx >= len(results):
                    raise IndexError

                row = results.iloc[idx]

                print(f"\nSelected:\n{row['title']}")

                default_name = (
                    row["title"]
                    .lower()
                    .replace(",", "")
                    .replace("/", "_")
                    .replace(" ", "_")
                )

                name = input(
                    f"Dataset name [{default_name}]: "
                ).strip()

                if not name:
                    name = default_name

                name = (
                    name.lower()
                    .replace(" ", "_")
                    .replace("/", "_")
                )

                print(f"\n✓ Added '{name}' (PID {row['pid']})")

                return name, str(row["pid"])

            except Exception:
                print("Invalid selection.")


# ────────────────────────────────────────────────────────────────
# Download a StatCan table
# ────────────────────────────────────────────────────────────────

def data_grabber(data_name, pid):

    base_path = os.path.join("data", data_name)
    content_path = os.path.join(base_path, "content")

    os.makedirs(content_path, exist_ok=True)

    api_url = (
        f"https://www150.statcan.gc.ca/t1/wds/rest/"
        f"getFullTableDownloadCSV/{pid}/en"
    )

    try:

        response = requests.get(api_url, timeout=30)
        response.raise_for_status()

        response_json = response.json()

        download_url = response_json["object"]

    except Exception as e:

        print(f"\nCould not retrieve download URL for PID {pid}")
        print(e)
        return pd.DataFrame()

    try:

        r = requests.get(download_url, timeout=120)
        r.raise_for_status()

        zip_path = os.path.join(base_path, f"{pid}.zip")

        with open(zip_path, "wb") as f:
            f.write(r.content)

        with ZipFile(zip_path, "r") as z:
            z.extractall(content_path)

    except Exception as e:

        print(f"\nDownload failed for PID {pid}")
        print(e)
        return pd.DataFrame()

    csv_path = os.path.join(content_path, f"{pid}.csv")

    if not os.path.exists(csv_path):

        print(f"\nCSV not found:\n{csv_path}")
        return pd.DataFrame()

    try:

        df = pd.read_csv(csv_path, low_memory=False)

        print(f"✓ Downloaded {data_name}")

        return df

    except Exception as e:

        print(e)
        return pd.DataFrame()


# ────────────────────────────────────────────────────────────────
# Main
# ────────────────────────────────────────────────────────────────

if __name__ == "__main__":

    datasets = {}

    print("=" * 60)
    print("Statistics Canada Dataset Downloader")
    print("=" * 60)

    while True:

        name, pid = pick_pid()

        if name is None:
            break

        print("\nDownloading...\n")

        df = data_grabber(name, pid)

        if not df.empty:
            datasets[name] = df

        again = input(
            "\nSearch for another dataset? (y/n): "
        ).strip().lower()

        if again != "y":
            break

    print("\n" + "=" * 60)
    print("Downloaded datasets")
    print("=" * 60)

    for name, df in datasets.items():

        print(f"\n{name}")
        print("-" * len(name))
        print(df.head())