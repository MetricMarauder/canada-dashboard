import janitor
import pandas as pd
import numpy as np
import os
from skimpy import skim

def load_available_datasets(searchTerm):
    datadir='data/'
    matches=[]

    if not os.path.exists(datadir):
        print("Error: data can't be found:")
        return None
    for root,dirs,files in os.walk(datadir):
        for d in dirs:
            if searchTerm.lower() in d.lower():
                searchpath=os.path.join(root,d)
                matches.append(searchpath)

    if not matches:
        print("No datasets found")
        return None

    print("Pick from below")
    for i, match in enumerate(matches):
        print(f"{i} {match}")

    try:
        choice=int(input("\n Select dataset row to load \n"))
        selection = matches[choice]
    except (ValueError,IndexError):
        print('Invalid selection')
        return None
    
    finalpath=os.path.join(selection,'content')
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

def scalar_multiplication(df):
    """
    Transforms the StatCan 'VALUE' column using its SCALAR_ID exponent,
    and removes the redundant scalar framework tracking columns.
    """
    
    # 1. Standardize core structural values and handle omissions safely
    df['VALUE'] = pd.to_numeric(df['VALUE'], errors='coerce')
    df['SCALAR_ID'] = pd.to_numeric(df['SCALAR_ID'], errors='coerce').fillna(0).astype(int)
    
    # 2. Execute mathematical base shift: Value * (10 ^ Scalar Exponent)
    df['VALUE'] = df['VALUE'] * (10 ** df['SCALAR_ID'])
    
    # 3. Clean scalar tracking frameworks out of the output dataframe
    drop_targets = ['SCALAR_ID', 'SCALAR_FACTOR']
    df = df.drop(columns=[col for col in drop_targets if col in df.columns])
    
    return df

def parse_ref_date(value):
    try:
        value = str(value).strip()

        if len(value) == 4 and value.isdigit():  # Annual
            return pd.Period(value, freq="Y")

        if "-Q" in value:  # Quarterly, e.g. 2024-Q1
            return pd.Period(value, freq="Q")

        return pd.to_datetime(value, errors="coerce")  # Monthly/daily

    except (ValueError, TypeError):
        return pd.NaT
    



def clean(df):
    df=scalar_multiplication(df)
    df["REF_DATE"] = df["REF_DATE"].apply(parse_ref_date)
    dfc=df.clean_names().remove_empty().reset_index(drop=True)
    skim(dfc)
    return dfc

    
def search_and_clean():
    print('Loading Canada statistics data')
    df=load_available_datasets(input('\n Please enter search term \n'))
    if df is None:
        return
    df=clean(df)

if __name__=='__main__':
    search_and_clean()