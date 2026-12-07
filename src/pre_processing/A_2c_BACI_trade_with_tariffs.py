#!/usr/bin/env python3
"""Process A_2c: Merge BACI trade data with tariffs by year and HS2 chapter."""

import sys
from pathlib import Path
import pandas as pd
import os


def merge_baci_with_tariffs_by_year_hs(
    baci_file, tariff_file, output_file, year, hs_chapter, tariff_year
):
    """
    Merge BACI trade data with BACI tariff data for a specific year and HS2 chapter.

    This is the parameterized version for modular execution (Snakemake workflow).

    Args:
        baci_file: str - Path to BACI input file
        tariff_file: str - Path to tariff input file
        output_file: str - Path to output file
        year: int - Trade year (1995-2024)
        hs_chapter: int - HS2 chapter code (26, 72, 73)
        tariff_year: int - Tariff data year

    Returns:
        Path to output parquet file: A_2c_BACI_trade_with_tariffs_HS{hs}_Y{year}.parquet

    Merge behavior:
    - Primary: Merge BACI with tariffs on [exp_iso3, imp_iso3, hs4] (HS6 level merging via hs4)
    - Backfill: Unmatched BACI rows get tariff_ad-valorem = 0 (assume zero tariff)
    """
    print(f">>> Merging BACI Trade Data with Tariffs (Year={year}, HS={hs_chapter})...")
    print(
        f">>> Using tariff data from year: {tariff_year} (mapped by Snakemake based on config.yaml)"
    )

    # ---------------------------------------------------------
    # STEP 1: Load BACI and Tariff Data
    # ---------------------------------------------------------
    print(f">>> 1. Loading BACI Trade Data and Tariffs (HS{hs_chapter}, Year {year})...")

    # Load BACI trade data
    baci_file = Path(baci_file)
    if not baci_file.exists():
        print(f"Error: BACI file not found: {baci_file}")
        return None

    df_baci = pd.read_parquet(baci_file, engine="pyarrow")
    print(f"   Loaded BACI trade (HS{hs_chapter}, Y{year}): {len(df_baci):,} rows")
    print(f"   Columns: {list(df_baci.columns)}")

    # Load tariff data
    tariff_file = Path(tariff_file)
    if tariff_file.exists():
        df_tariffs = pd.read_parquet(tariff_file, engine="pyarrow")
        print(f"   Loaded tariffs (HS{hs_chapter}, Y{tariff_year}): {len(df_tariffs):,} rows")
        print(f"   Columns: {list(df_tariffs.columns)}")
    else:
        print(f"   Warning: Tariff file not found: {tariff_file}")
        print("   All rows will get tariff_ad-valorem = 0")
        df_tariffs = None

    # ---------------------------------------------------------
    # STEP 2: Prepare Tariff Data for Merge
    # ---------------------------------------------------------
    if df_tariffs is not None:
        print(">>> 2. Preparing Tariff Data for Merge...")

        # Select relevant columns and rename for merge
        df_tariffs_merge = df_tariffs[["exp_iso3", "imp_iso3", "hs4", "tariff_ad-valorem"]].copy()
        df_tariffs_merge = df_tariffs_merge.drop_duplicates(
            subset=["exp_iso3", "imp_iso3", "hs4"], keep="first"
        )
        print(f"   After deduplication: {len(df_tariffs_merge):,} unique triplets")

    # ---------------------------------------------------------
    # STEP 3: Merge BACI with Tariffs
    # ---------------------------------------------------------
    print(">>> 3. Merging BACI with Tariffs...")

    if df_tariffs_merge is not None and not df_tariffs_merge.empty:
        # LEFT merge: preserve all BACI rows, add tariff data where available
        df_merged = df_baci.merge(
            df_tariffs_merge, on=["exp_iso3", "imp_iso3", "hs4"], how="left", validate="many_to_one"
        )

        # Count matches
        matched = df_merged["tariff_ad-valorem"].notna().sum()
        unmatched = df_merged["tariff_ad-valorem"].isna().sum()
        print(f"   Matched rows: {matched:,}")
        print(f"   Unmatched rows (will get tariff = 0): {unmatched:,}")

        # Fill unmatched tariffs with 0
        df_merged["tariff_ad-valorem"] = df_merged["tariff_ad-valorem"].fillna(0)
    else:
        # No tariff data available, add column with all zeros
        df_merged = df_baci.copy()
        df_merged["tariff_ad-valorem"] = 0.0
        print("   No tariff data available, all rows get tariff_ad-valorem = 0")

    # ---------------------------------------------------------
    # STEP 4: Finalize and Save
    # ---------------------------------------------------------
    print(">>> 4. Saving Merged Trade with Tariffs...")

    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    # Ensure column order: original BACI columns + tariff
    final_cols = list(df_baci.columns) + ["tariff_ad-valorem"]
    df_final = df_merged[final_cols].copy()

    df_final.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

    print(f"   Saved: {output_file.name}")
    print(f"   File size: {os.path.getsize(output_file) / 1024**2:.1f} MB")
    print(f"   Rows: {len(df_final):,}")
    print(f"   Columns: {len(df_final.columns)}")

    return output_file


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(
            "Usage: python A_2c_BACI_trade_with_tariffs.py <baci_file> <tariff_file> <output_file>"
        )
        print("  baci_file: Path to BACI filtered parquet file")
        print("  tariff_file: Path to tariff parquet file")
        print("  output_file: Path to output parquet file")
        print("\nYear and HS chapter are automatically extracted from output file path.")
        sys.exit(1)

    baci_file = sys.argv[1]
    tariff_file = sys.argv[2]
    output_file = sys.argv[3]

    # Extract year and hs_chapter from output filename
    # Pattern: A_2c_BACI_trade_with_tariffs_HS{hs}_Y{year}.parquet
    import re

    output_path = Path(output_file)
    filename = output_path.stem  # Remove .parquet extension

    match = re.search(r"HS(\d+)_Y(\d+)", filename)
    if not match:
        print(f"Error: Could not extract year and HS chapter from {filename}")
        print("Expected format: ...HS{hs}_Y{year}...")
        sys.exit(1)

    hs_chapter = int(match.group(1))
    year = int(match.group(2))

    # Determine tariff_year from tariff filename
    tariff_path = Path(tariff_file)
    tariff_filename = tariff_path.stem
    tariff_match = re.search(r"HS(\d+)_Y(\d+)", tariff_filename)
    if tariff_match:
        tariff_year = int(tariff_match.group(2))
    else:
        tariff_year = year  # Default to trade year if can't extract

    merge_baci_with_tariffs_by_year_hs(
        baci_file, tariff_file, output_file, year, hs_chapter, tariff_year
    )
