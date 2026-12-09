"""
Analysis script for Canada statistics data.
Cleans standard StatCan CSV downloads into an analysis-ready dataframe.
"""

import pandas as pd
import numpy as np
import os
import janitor
from skimpy import skim


def load_available_datasets(name):
    """Load CSV files from the data directory."""
    targetdir = 'data/'
    matches = []

    if not os.path.exists(targetdir):
        print('Error: data folder does not exist')
        return None

    for root, dirs, files in os.walk(targetdir):
        for d in dirs:
            if name.lower() in d.lower():
                searchpath = os.path.join(root, d)
                matches.append(searchpath)

    if not matches:
        print(f'No datasets found for {name}')
        return None

    print("Pick from below:")
    for i, match in enumerate(matches):
        print(f'{i} {match}')

    try:
        choice = int(input("\n Select dataset row to load  \n "))
        selection = matches[choice]
    except (ValueError, IndexError):
        print('Invalid Selection')
        return None

    finalpath = os.path.join(selection, 'content')
    if not os.path.exists(finalpath):
        print('Final path was not detected \n')
        return None

    for file in os.listdir(finalpath):
        if file.endswith('.csv') and not file.endswith('_MetaData.csv'):
            csv_path = os.path.join(finalpath, file)
            print(f'\n Loading {csv_path}...')
            return pd.read_csv(csv_path, low_memory=False)

    print("Could not find the data CSV file")
    return None


def parse_ref_date(val):
    """Parse StatCan REF_DATE, handling annual, monthly, and fiscal-year formats."""
    if pd.isna(val):
        return pd.NaT
    s = str(val).strip()
    try:
        if '/' in s:                       # fiscal year e.g. "2020/2021"
            return pd.to_datetime(s.split('/')[0], format='%Y')
        elif len(s) == 4:                  # annual e.g. "2020"
            return pd.to_datetime(s, format='%Y')
        elif len(s) == 7 and '-' in s:      # monthly e.g. "2020-01"
            return pd.to_datetime(s, format='%Y-%m')
        else:                                # fallback
            return pd.to_datetime(s, errors='coerce')
    except (ValueError, TypeError):
        return pd.NaT


def _strip_object_columns(df):
    """
    Strip leading/trailing whitespace from all string/object columns.
    (Not using pyjanitor's chain here since strip_whitespace isn't a
    real method in the installed janitor version — do it directly with
    pandas instead.)
    """
    for col in df.select_dtypes(include=['object']).columns:
        df[col] = df[col].str.strip()
    return df


def clean(df, keep_status=('', 'E'), verbose=True):
    """
    General-purpose cleaner for Statistics Canada CSV downloads.

    Parameters
    ----------
    df : pd.DataFrame
        Raw StatCan dataframe.
    keep_status : tuple
        STATUS codes to keep. '' = normal, 'E' = use with caution.
        Common StatCan codes: 'F' = too unreliable, 'x' = suppressed,
        '..' = not available. Widen/narrow this depending on your tolerance.
    verbose : bool
        Print a short summary of what was dropped/changed at each step.

    Returns
    -------
    pd.DataFrame
        Cleaned dataframe with snake_case columns and a 'true_value' column
        (value adjusted for scalar_factor).
    """
    STATCAN_METADATA_COLS = [
        "dguid", "uom", "uom_id", "scalar_id",
        "vector", "coordinate", "symbol", "terminated", "decimals"
    ]

    n_start = len(df)

    # 1. Standardize column names, drop empty rows/cols, strip whitespace
    dfc = df.clean_names().remove_empty()
    dfc = _strip_object_columns(dfc)

    # 2. Handle STATUS explicitly instead of blind-dropping on value
    if 'status' in dfc.columns:
        dfc['status'] = dfc['status'].fillna('')
        before = len(dfc)
        dfc = dfc[dfc['status'].isin(keep_status)]
        if verbose:
            print(f"[STATUS filter] kept {len(dfc)}/{before} rows "
                  f"(status in {keep_status})")
    else:
        before = len(dfc)
        dfc = dfc.dropna(subset=['value'])
        if verbose:
            print(f"[No STATUS column] dropped {before - len(dfc)} rows "
                  f"with missing value")

    # 3. Parse ref_date based on actual format (annual/monthly/fiscal-year)
    dfc['ref_date'] = dfc['ref_date'].apply(parse_ref_date)
    n_baddate = dfc['ref_date'].isna().sum()
    if verbose and n_baddate:
        print(f"[ref_date parse] {n_baddate} rows could not be parsed "
              f"and are now NaT (inspect before dropping)")

    # 4. Ensure value is numeric
    dfc['value'] = pd.to_numeric(dfc['value'], errors='coerce')

    # 5. Apply scalar_factor to get real values
    scalar_map = {
        'units': 1,
        'thousands': 1_000,
        'millions': 1_000_000,
        'billions': 1_000_000_000,
    }
    if 'scalar_factor' in dfc.columns:
        multiplier = (
            dfc['scalar_factor']
            .astype(str)
            .str.lower()
            .map(scalar_map)
            .fillna(1)
        )
    else:
        multiplier = 1

    dfc['true_value'] = dfc['value'] * multiplier

    # 6. Drop StatCan internal/housekeeping columns, only if present
    dfc = dfc.drop(columns=STATCAN_METADATA_COLS, errors='ignore')

    dfc = dfc.reset_index(drop=True)

    if verbose:
        print(f"[Done] {n_start} -> {len(dfc)} rows after cleaning "
              f"({n_start - len(dfc)} removed)")
        print("Generating Report \n")
        skim(dfc)

    return dfc


def main():
    """Main cleaning pipeline (manual/interactive use)."""
    print("Loading Canada statistics data...")
    df = load_available_datasets(input("Please enter the search term \n"))
    if df is None:
        return
    clean(df)


if __name__ == "__main__":
    main()