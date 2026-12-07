#!/usr/bin/env python
# coding: utf-8

import pycountry
import pandas as pd
import numpy as np
import os
import json
import sys
from pathlib import Path
from typing import Optional

# ISO3 -> RemindCode
# Prefer repository definitions when available
repo_root = None
current_path = Path(__file__).resolve()
for p in current_path.parents:
    if (p / "config" / "definitions.py").exists():
        repo_root = p
        break

USE_DEFS = False
if repo_root is not None:
    sys.path.insert(0, str(repo_root))
    try:
        from config import definitions as defs

        USE_DEFS = True
    except Exception:
        USE_DEFS = False

if USE_DEFS:
    REGION_MAP_PATH = Path(defs.RAW_FOLDER) / "regionmappingH12.csv"
    OUTPUT_FOLDER = str(defs.OUTPUT_FOLDER)
else:
    # Fallback defaults if definitions not found
    REGION_MAP_PATH = Path("regionmappingH12.csv")
    OUTPUT_FOLDER = "output"


def update_names_row(row, name_cols, manual_aliases=None, iso3_col="iso3"):
    """
    Update a single row of country names according to rules:
    1. name_1 is the default
    2. name_2..n are checked against previous names, duplicates removed
       and moved to the first free cell from left to right
    3. manual_aliases are appended to first free cells if not duplicates
    """
    # Normalize empty strings -> NaN
    row[name_cols] = row[name_cols].replace("", np.nan)

    # Start with name_1 as existing
    existing = set()
    if pd.notna(row[name_cols[0]]):
        existing.add(row[name_cols[0]])

    # Collect all current values in name_2..n
    values_to_place = [row[c] for c in name_cols[1:] if pd.notna(row[c])]

    # Clear name_2..n for repositioning
    for c in name_cols[1:]:
        row[c] = np.nan

    # Place values in first free cell from left to right
    for val in values_to_place:
        if val in existing:
            continue  # skip duplicates
        for c in name_cols[1:]:
            if pd.isna(row[c]):
                row[c] = val
                existing.add(val)
                break

    # Add manual aliases
    if manual_aliases is not None:
        iso3 = row[iso3_col]
        if iso3 in manual_aliases:
            for alias in manual_aliases[iso3]:
                if alias in existing:
                    continue
                # place in first free cell
                inserted = False
                for c in name_cols[1:]:
                    if pd.isna(row[c]):
                        row[c] = alias
                        existing.add(alias)
                        inserted = True
                        break
                # if all existing columns full, create new columns dynamically
                if not inserted:
                    idx = len(name_cols) + 1
                    while True:
                        new_col = f"name_{idx}"
                        if new_col not in row.index:
                            row[new_col] = alias
                            name_cols.append(new_col)
                            break
                        elif pd.isna(row[new_col]):
                            row[new_col] = alias
                            break
                        else:
                            idx += 1
    return row


def stack_unm49_fallbacks(df):
    """
    Return one row per UNM49 code: primary `unm49` rows plus a copy of each row keyed by its
    `unm49_fallback`, so JSON caches keyed by UNM49 resolve both codes (e.g. GBR 926 and 826).
    """
    df = df.dropna(subset=["unm49"]).copy()
    df["unm49"] = df["unm49"].astype(str).str.zfill(3)
    if "unm49_fallback" in df.columns:
        fb = df[df["unm49_fallback"].notna()].copy()
        fb["unm49"] = fb["unm49_fallback"].astype(float).astype(int).astype(str).str.zfill(3)
        df = pd.concat([df, fb], ignore_index=True)
    return df.drop_duplicates(subset=["unm49"], keep="first")


def process_region_mapping(
    region_map_path: Optional[Path] = None,
    output_folder: Optional[str] = None,
    write_cache: bool = True,
    check_codes: Optional[list] = None,
    verbose: bool = True,
):
    """
    Generate REMIND H12 region mapping CSV and optional JSON cache.
    Returns dict with 'csv' and 'json' paths.
    """

    map_path = Path(region_map_path) if region_map_path is not None else Path(REGION_MAP_PATH)
    out_folder = Path(output_folder) if output_folder is not None else Path(OUTPUT_FOLDER)
    out_folder.mkdir(parents=True, exist_ok=True)

    if verbose:
        print(f"Using region mapping source: {map_path}")

    records = []

    # =========================
    # Pycountry country data download and processing
    # =========================
    for c in pycountry.countries:
        record = {
            "name_2": c.name,
            "name_3": getattr(c, "official_name", None),
            "name_4": getattr(c, "common_name", None),
            "unm49": c.numeric.zfill(3) if hasattr(c, "numeric") else None,
            "iso3": c.alpha_3,
        }
        records.append(record)

    df_countries = pd.DataFrame(records)

    region_map_df = pd.read_csv(map_path, sep=None, engine="python")

    region_map_df = region_map_df[["CountryCode", "RegionCode", "X"]]

    df_countries = df_countries.merge(
        region_map_df.rename(columns={"CountryCode": "iso3", "X": "name_1"}), on="iso3", how="left"
    )

    # =========================
    # ADD MANUAL UNM49 AND COUNTRY FIXES
    # =========================
    # Alternative UNM49 codes used by trade statistics (BACI/Comtrade). The listed code becomes
    # `unm49`, the pycountry code moves to `unm49_fallback`; both must resolve to the country.
    manual_unm49_fallback = {
        "FRA": "251",  # France
        "NOR": "579",  # Norway
        "CHE": "757",  # Switzerland
        "USA": "842",  # United States of America
        "IND": "699",  # India
        "GBR": "926",  # United Kingdom (BACI uses 826, kept as fallback)
        "ATA": "080",  # Antarctica
        "TWN": "490",  # "Other Asia, nes" = Taiwan in BACI/Comtrade (pycountry: 158)
        # historical BACI reporters, assigned to their (main) successor as in mrmfa
        "BEL": "058",  # Belgium-Luxembourg (...1998)
        "ZAF": "711",  # Southern African Customs Union (...1999)
        "SDN": "736",  # Sudan (...2011)
        "SRB": "891",  # Serbia and Montenegro (...2005)
        "CUW": "530",  # Netherlands Antilles (...2010)
    }

    manual_aliases = {
        "TUR": ["TÃ¼rkiye", "Türkiye", "TÃƒÂ¼rkiye", "Turkey"],
        "USA": ["United States of America", "USA", "United States"],
        "VNM": ["Vietnam", "Viet Nam"],
        "RUS": ["Russia", "Russian Federation"],
        "SYR": ["Syria", "Syrian Arab Republic"],
        "IRN": ["Iran, Islamic Republic of"],
        "KOR": ["South Korea"],
        "PRK": ["North Korea", "D.P.R. Korea"],  # WorldSteel spelling
        "TWN": ["Taiwan", "Taiwan Province of China", "Other Asia, nes", "Taiwan, China"],
        "MKD": ["Macedonia", "North Macedonia"],
        "TZA": ["Tanzania", "Tanzania United Republic"],
        "COD": ["Democratic Republic of the Congo", "Congo the Democratic Rep"],
        "LAO": ["Laos", "Lao People's Democratic"],
        "CIV": ["Ivory Coast", "Cote d Ivoire"],
        "BRN": ["Brunei", "Brunei Darussalam"],
        "TLS": ["East Timor", "Timor-Leste"],
    }

    df_countries["unm49_fallback"] = df_countries["iso3"].map(manual_unm49_fallback)
    mask = df_countries["unm49_fallback"].notna()

    df_countries.loc[mask, ["unm49", "unm49_fallback"]] = df_countries.loc[
        mask, ["unm49_fallback", "unm49"]
    ].to_numpy()

    df_countries = df_countries[
        ["iso3", "RegionCode", "unm49", "unm49_fallback", "name_1", "name_2", "name_3", "name_4"]
    ]
    df_countries["name_5"] = np.nan
    df_countries["name_6"] = np.nan

    name_cols = ["name_1", "name_2", "name_3", "name_4", "name_5", "name_6"]

    # 1. Normalize empty cells
    df_countries[name_cols] = df_countries[name_cols].replace("", np.nan)

    # 2. Apply aliases
    df_countries = df_countries.apply(
        update_names_row,
        axis=1,
        name_cols=name_cols.copy(),  # copy to avoid modifying original list
        iso3_col="iso3",
        manual_aliases=manual_aliases,
    )

    # =========================
    # Output generation
    # =========================

    out_map = os.path.join(out_folder, "Remind_H12_unm49_iso3_region_mapping.csv")
    df_countries.to_csv(out_map, index=False)

    # Also write a JSON cache (unm49 -> {iso3, RegionCode}) for fast programmatic loading
    cache_path = os.path.join(out_folder, "Remind_H12_unm49_iso3_region_mapping.json")
    try:
        # Ensure unm49 is a zero-padded string
        cache_df = stack_unm49_fallbacks(df_countries)
        cache_dict = cache_df.set_index("unm49")[["iso3", "RegionCode"] + name_cols].to_dict(
            orient="index"
        )
        with open(cache_path, "w", encoding="utf-8") as jf:
            json.dump(cache_dict, jf, ensure_ascii=False, indent=2)
        if verbose:
            print(f"Wrote region mapping cache: {cache_path}")
    except Exception as e:
        print("Failed to write mapping cache:", e)

    # -----------------
    # Debug checks for specific UNM49 codes before export
    # -----------------
    if check_codes is None:
        check_codes = ["926", "080", "250", "251", "840", "842"]

    try:
        # Ensure unm49 fields are zero-padded strings
        df_check = df_countries.copy()
        if "unm49" in df_check.columns:
            df_check["unm49"] = df_check["unm49"].astype(str).str.zfill(3)
        if "unm49_fallback" in df_check.columns:
            df_check["unm49_fallback"] = df_check["unm49_fallback"].astype(str).str.zfill(3)

        mask = pd.Series(False, index=df_check.index)
        if "unm49" in df_check.columns:
            mask = mask | df_check["unm49"].isin(check_codes)
        if "unm49_fallback" in df_check.columns:
            mask = mask | df_check["unm49_fallback"].isin(check_codes)

        if verbose:
            print(f"Debug: rows matching UNM49 codes {check_codes}:")
        if mask.any():
            cols_to_show = [
                c
                for c in ["iso3", "unm49", "unm49_fallback", "RegionCode", "name_1", "name_2"]
                if c in df_check.columns
            ]
            print(df_check.loc[mask, cols_to_show].to_string(index=False))
        else:
            if verbose:
                print(f"No rows found for UNM49 codes: {check_codes}")
    except Exception as e:
        print("Debug check failed:", e)

    return {"csv": out_map, "json": cache_path if write_cache else None}


if __name__ == "__main__":
    process_region_mapping()
