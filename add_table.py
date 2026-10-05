"""
Run this manually whenever you want to add a new table to track.
python add_table.py
"""

from pid_search import search_pids
from config import add_tracked_table
import pandas as pd


def main():
    keyword = input("Search term for StatCan table: ").strip()
    results = search_pids(keyword, max_results=20)

    if results.empty:
        print("No matches found.")
        return

    pd.set_option("display.max_colwidth", None)
    print(results[["pid", "title", "frequency"]].to_string())

    idx = int(input("\nRow number to track: "))
    row = results.iloc[idx]

    default_name = row["title"].lower().replace(",", "").replace("/", "_").replace(" ", "_")
    name = input(f"Name for this table [{default_name}]: ").strip() or default_name

    add_tracked_table(name, row["pid"])


if __name__ == "__main__":
    main()