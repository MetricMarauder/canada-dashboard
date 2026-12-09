import requests
import pandas as pd


def search_pids(keyword: str, max_results: int = 10) -> pd.DataFrame:
    """
    Search Statistics Canada for table PIDs matching a keyword.

    Args:
        keyword:     Search term (e.g. 'GDP industry', 'labour force')
        max_results: Max rows to return

    Returns:
        DataFrame with pid, title, frequency, release_date
    """
    url = "https://www150.statcan.gc.ca/t1/wds/rest/getAllCubesListLite"
    print("Fetching StatCan catalogue... (one-time, may take ~5s)")

    response = requests.get(url)
    response.raise_for_status()
    tables = response.json()

    keyword_lower = keyword.lower()
    matches = [
        {
            "pid":          str(t["productId"]),
            "title":        t["cubeTitleEn"],
            "frequency":    t.get("frequencyCode", "N/A"),
            "release_date": t.get("releaseTime", "N/A"),
        }
        for t in tables
        if keyword_lower in t.get("cubeTitleEn", "").lower()
    ]

    if not matches:
        print(f"  No tables found for '{keyword}'")
        return pd.DataFrame()

    return pd.DataFrame(matches).head(max_results)