from pathlib import Path
from dataclasses import dataclass
import pandas as pd
import numpy as np
from typing import List
from helpers import kerken, BepaalOutputBestandCollectPerDag

pd.options.mode.chained_assignment = None  # default='warn'

@dataclass
class CollecteItem:
    index: int | None
    doel: str

    def MaakNaam(self) -> str:
        if (self.index is not None):
            return f"Col-{self.index}: {self.doel}"
        else:
            return self.doel

@dataclass
class CollectesPerDag:
    datum: pd.Timestamp
    bijzonderheden: str
    collectes: list[CollecteItem]


def collectesPerDagNaarDataframe(data: list[CollectesPerDag]) -> pd.DataFrame:
    # Determine max number of collections
    max_collections = max(len(d.collectes) for d in data)

    rows = []
    for d in data:
        row = {
            "Datum": d.datum,
            "Bijzonderheden": d.bijzonderheden,
        }

        # Convert collections using ToString()
        collection_strings = [c.MaakNaam() for c in d.collectes]

        # Fill dynamic collection columns
        for i in range(max_collections):
            row[f"Collecte_{i+1}"] = (
                collection_strings[i] if i < len(collection_strings) else None
            )

        rows.append(row)

    return pd.DataFrame(rows)

def clean_doel(doel: str) -> str:
    """Clean up collecte doel by removing description separators like '-------- ... --------'."""
    if pd.isna(doel):
        return doel
    # Remove anything after newline followed by dashes (e.g., "\n -------- Kinderkerstviering --------")
    import re
    doel = re.sub(r'\s*\n\s*-{5,}.*', '', doel)
    return doel.strip()

def process_church_sheet(df: pd.DataFrame, kerk: str) -> List[CollectesPerDag]:
    """Process a single church sheet and return list of CollectesPerDag."""
    # Rename columns: Datum, Bijzonderheden, 1ste rondgang, 2de, 3de
    df.columns = ["Datum", "Bijzonderheden", "1", "2", "3"]

    # Forward fill the dates
    df["Datum"] = df["Datum"].ffill()

    # Replace K&E and remove "Wel samenkomst, geen collecte"
    df.replace("K&E", "Kerk en Eredienst", inplace=True)
    df.replace("Wel samenkomst, geen collecte", np.nan, inplace=True)

    # Clean up collecte doelen (remove description separators)
    for col in ["1", "2", "3"]:
        df[col] = df[col].apply(clean_doel)

    # Drop rows where all collecte columns are NaN
    df.dropna(inplace=True, how="all", subset=["1", "2", "3"])

    # Filter out non-date rows (like "Legenda") by converting to datetime and dropping NaT
    df["Datum"] = pd.to_datetime(df["Datum"], errors="coerce")
    df = df.dropna(subset=["Datum"])

    dates = df["Datum"].unique()
    collections: List[CollectesPerDag] = []

    for data in dates:
        church_data_df = df[df["Datum"] == data]

        collectionPerDay: CollectesPerDag = CollectesPerDag(data, "", [])

        def AddCollectionForItem(row):
            for i in ["1", "2", "3"]:
                item = row[i]
                if pd.notna(item):
                    if item not in [collection.doel for collection in collectionPerDay.collectes]:
                        collectionPerDay.collectes.append(CollecteItem(int(i), item))

        if len(church_data_df) == 1:  # only one row for this date
            row = church_data_df.iloc[0]
            specialItem = row["Bijzonderheden"]
            if pd.notna(specialItem):
                collectionPerDay.bijzonderheden = specialItem
            AddCollectionForItem(row)
        else:  # multiple rows for this date
            specialItems = church_data_df["Bijzonderheden"].dropna().values
            if len(specialItems) > 0:
                collectionPerDay.bijzonderheden = "| ".join(specialItems)
            for _, data_row in church_data_df.iterrows():
                AddCollectionForItem(data_row)

        collections.append(collectionPerDay)

    return collections

def bepaalCollectes2027():
    xls = pd.ExcelFile(r"input/Collecterooster_PGK_2027_definitief_dd_30-11-2026_drie_varianten.xlsx")

    # Map church codes to sheet names
    church_sheets = {
        "BK": "Broederkerk",
        "OH": "Open Hof",
        "WK": "Westerkerk"
    }

    for kerk in kerken:
        sheet_name = church_sheets[kerk]
        df = xls.parse(sheet_name=sheet_name, header=None, skiprows=2)
        collections = process_church_sheet(df, kerk)

        df_resultaat = collectesPerDagNaarDataframe(collections)
        df_resultaat.to_excel(BepaalOutputBestandCollectPerDag(kerk), index=False)


if __name__ == "__main__":
    bepaalCollectes2027()

    