import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3d1_manual_review_correction import (
    default_review_csv_for_chapter,
    ensure_review_csv_exists,
)

# --- PATH SETUP END ---

# Load config.yaml for transport year mapping
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)

TRANSPORT_YEARS = CONFIG.get("transport_years", [2016, 2017, 2018, 2019, 2020, 2021])
TRANSPORT_YEAR_MAPPING = CONFIG.get("transport_year_mapping", {})


def get_transport_year_from_config(baci_year):
    """
    Map a BACI year to an available transport year using config.yaml mapping.
    """
    baci_year = int(baci_year)

    if baci_year in TRANSPORT_YEARS:
        return baci_year

    for year_range, target_year in TRANSPORT_YEAR_MAPPING.items():
        if "-" in year_range:
            start, end = map(int, year_range.split("-"))
            if start <= baci_year <= end:
                return target_year

    return min(TRANSPORT_YEARS, key=lambda x: (abs(x - baci_year), -(x - baci_year)))


def backfill_transport_costs(df, cost_col, df_regional_transport=None):
    """
    Hierarchical backfilling strategy for NaN values in transport costs.
    Backfilling with regional aggregates only.

    OPTIMIZED:
    - Only merge rows with NaN values (not entire dataframe)
    - Deduplicate regional data before merge
    - Use indexed join for speed
    """
    initial_nan = df[cost_col].isna().sum()
    if initial_nan == 0:
        print(f"   {cost_col}: No NaN values, skipping backfill")
        return df

    print(f">>> Backfilling {cost_col}... Initial NaN: {initial_nan:,}")

    # Fill with regional aggregates (OPTIMIZED)
    if df_regional_transport is not None:
        print("   Filling with regional aggregates...")
        remaining_nan_before = df[cost_col].isna().sum()

        if cost_col not in df_regional_transport.columns:
            print(f"      Regional column '{cost_col}' not found, skipping")
            return df

        # OPTIMIZATION 1: Deduplicate regional data before merge
        # Keep only first row for each unique (year, hs4, exp_region, imp_region) combination
        regional_lookup = (
            df_regional_transport[["year", "hs4", "exp_region", "imp_region", cost_col]]
            .drop_duplicates(subset=["year", "hs4", "exp_region", "imp_region"], keep="first")
            .rename(columns={cost_col: f"{cost_col}_regional"})
        )

        print(f"      Regional data unique combinations: {len(regional_lookup):,}")

        # OPTIMIZATION 2: Only merge rows with NaN (not entire dataframe)
        missing_mask = df[cost_col].isna()
        if missing_mask.any():
            # Extract only the rows that need backfilling
            df_missing = df[missing_mask].reset_index(drop=True).copy()

            # Merge on regional level
            df_backfilled = df_missing.merge(
                regional_lookup, on=["year", "hs4", "exp_region", "imp_region"], how="left"
            )

            # Update values in original dataframe (VECTORIZED - much faster)
            backfill_col = f"{cost_col}_regional"
            if backfill_col in df_backfilled.columns:
                backfill_mask = df_backfilled[backfill_col].notna()
                if backfill_mask.any():
                    # Get the indices of rows with valid backfill values
                    missing_indices = np.where(missing_mask)[0]
                    backfill_indices = missing_indices[backfill_mask.values]

                    # Vectorized assignment (much faster than for loop)
                    df.loc[backfill_indices, cost_col] = df_backfilled.loc[
                        backfill_mask, backfill_col
                    ].values

        remaining_nan_after = df[cost_col].isna().sum()
        filled_regional = remaining_nan_before - remaining_nan_after
        print(f"      Filled {filled_regional:,}, {remaining_nan_after:,} remaining")
    else:
        print("      No regional data available for backfilling")

    return df


def merge_bilateral_trade_with_transport_by_year_hs(
    baci_tariffs_file,
    unctad_iso3_file,
    unctad_regional_file,
    oecd_iso3_file,
    oecd_regional_file,
    output_file,
    year,
    hs_chapter,
    transport_year=None,
):
    """
    Merge BACI trade data with UNCTAD and/or OECD transport costs for a specific year and HS2 chapter.

    Data integration strategy:
    - Loads both UNCTAD and OECD data if available
    - Creates separate columns for each source
    - Keeps all available transport cost columns for downstream flexibility
    - Both sources used for backfilling gaps

    Args:
        baci_tariffs_file: Path to BACI trade with tariffs parquet file
        unctad_iso3_file: Path to UNCTAD ISO3-level transport parquet file
        unctad_regional_file: Path to UNCTAD regional transport parquet file
        oecd_iso3_file: Path to OECD ISO3-level transport parquet file
        oecd_regional_file: Path to OECD regional transport parquet file
        output_file: Path to output parquet file
        year: Trade year (1995-2024)
        hs_chapter: HS2 chapter code (26, 72, 73)
        transport_year: Transport data year (optional)
    """
    if transport_year is None:
        transport_year = get_transport_year_from_config(year)

    # Get transport parameter column names from config.yaml
    transport_params = CONFIG.get("transport_params", {})
    unctad_transport_param = transport_params.get(
        "UNCTAD_transport_param", "Ad-valorem freight rate"
    )
    oecd_transport_param = transport_params.get("OECD_transport_param", "OECD_transport_ad-valorem")

    print(f">>> Merging BACI Trade Data with Transport Costs (Year={year}, HS={hs_chapter})...")
    print(f">>> Transport year mapping: {year} -> {transport_year}")
    print(
        f">>> Transport parameters from config: UNCTAD='{unctad_transport_param}', OECD='{oecd_transport_param}'"
    )

    # ---------------------------------------------------------
    # STEP 1: Load BACI data
    # ---------------------------------------------------------
    print(f">>> 1. Loading BACI Trade with Tariffs (HS{hs_chapter}, Year {year})...")

    baci_tariffs_path = Path(baci_tariffs_file)
    if not baci_tariffs_path.exists():
        print(f"Error: BACI with tariffs file not found: {baci_tariffs_path}")
        return None

    df_baci = pd.read_parquet(baci_tariffs_path, engine="pyarrow")
    print(f"   Loaded BACI trade: {len(df_baci):,} rows")
    print(f"   Columns: {list(df_baci.columns)}")

    # ---------------------------------------------------------
    # STEP 2: Load both UNCTAD and OECD transport data (if available)
    # ---------------------------------------------------------
    print(">>> 2. Loading Transport Data (UNCTAD and OECD)...")

    oecd_iso3_path = Path(oecd_iso3_file)
    oecd_regional_path = Path(oecd_regional_file)
    unctad_iso3_path = Path(unctad_iso3_file)
    unctad_regional_path = Path(unctad_regional_file)

    df_oecd_iso3 = None
    df_oecd_regional = None
    df_unctad_iso3 = None
    df_unctad_regional = None

    # Load OECD if available
    if oecd_iso3_path.exists():
        print("   Loading OECD transport data...")
        df_oecd_iso3 = pd.read_parquet(oecd_iso3_path, engine="pyarrow")
        print(f"      OECD ISO3: {len(df_oecd_iso3):,} rows")
        if oecd_regional_path.exists():
            df_oecd_regional = pd.read_parquet(oecd_regional_path, engine="pyarrow")
            print(f"      OECD Regional: {len(df_oecd_regional):,} rows (for backfilling)")
    else:
        print(f"   OECD transport data not available: {oecd_iso3_path}")

    # Load UNCTAD if available
    if unctad_iso3_path.exists():
        print("   Loading UNCTAD transport data...")
        df_unctad_iso3 = pd.read_parquet(unctad_iso3_path, engine="pyarrow")
        print(f"      UNCTAD ISO3: {len(df_unctad_iso3):,} rows")
        if unctad_regional_path.exists():
            df_unctad_regional = pd.read_parquet(unctad_regional_path, engine="pyarrow")
            print(f"      UNCTAD Regional: {len(df_unctad_regional):,} rows (for backfilling)")
    else:
        print(f"   UNCTAD transport data not available: {unctad_iso3_path}")

    if df_oecd_iso3 is None and df_unctad_iso3 is None:
        print("Error: Neither OECD nor UNCTAD transport data found")
        return None

    # ---------------------------------------------------------
    # STEP 3: Standardize Column Names
    # ---------------------------------------------------------
    print(">>> 3. Standardizing Column Names...")

    # Process OECD data
    if df_oecd_iso3 is not None:
        df_oecd_iso3 = df_oecd_iso3.rename(
            columns={
                "Year": "year",
                "Origin_ISO3": "exp_iso3",
                "Origin_Region": "exp_region",
                "Destination_ISO3": "imp_iso3",
                "Destination_Region": "imp_region",
                "HS4": "hs4",
            }
        )
        # Rename OECD column if it exists but isn't yet named properly
        if (
            "Ad-valorem freight rate" in df_oecd_iso3.columns
            and oecd_transport_param not in df_oecd_iso3.columns
        ):
            df_oecd_iso3 = df_oecd_iso3.rename(
                columns={"Ad-valorem freight rate": oecd_transport_param}
            )

    # Process UNCTAD data
    if df_unctad_iso3 is not None:
        df_unctad_iso3 = df_unctad_iso3.rename(
            columns={
                "Year": "year",
                "Origin_ISO3": "exp_iso3",
                "Origin_Region": "exp_region",
                "Destination_ISO3": "imp_iso3",
                "Destination_Region": "imp_region",
                "HS4": "hs4",
            }
        )
        # Keep UNCTAD column with its original naming convention

    # ---------------------------------------------------------
    # STEP 4: Merge BACI with Transport Costs
    # ---------------------------------------------------------
    print(">>> 4. Merging BACI with Transport Costs...")

    df_baci_for_merge = df_baci.copy()
    df_baci_for_merge["year"] = transport_year

    # Start with just BACI
    df_merged = df_baci_for_merge.copy()

    # Merge OECD if available
    if df_oecd_iso3 is not None:
        print("   Merging OECD transport data...")

        # Select only OECD columns we want to keep
        oecd_cols = ["exp_iso3", "imp_iso3", "year", "hs4", "exp_region", "imp_region"]
        oecd_transport_cols = [c for c in df_oecd_iso3.columns if c not in oecd_cols]
        oecd_merge_cols = oecd_cols + oecd_transport_cols

        df_oecd_select = df_oecd_iso3[
            [c for c in oecd_merge_cols if c in df_oecd_iso3.columns]
        ].copy()

        df_merged = df_merged.merge(
            df_oecd_select,
            left_on=["exp_iso3", "imp_iso3", "year", "hs4"],
            right_on=["exp_iso3", "imp_iso3", "year", "hs4"],
            how="left",
            suffixes=("", "_oecd"),
        )

        oecd_cols_in_merged = [c for c in oecd_transport_cols if c in df_merged.columns]
        matched_oecd = oecd_cols_in_merged[0] if oecd_cols_in_merged else None
        if matched_oecd:
            matched_oecd = df_merged[matched_oecd].notna().sum()
        else:
            matched_oecd = 0
        print(f"      OECD matches: {matched_oecd:,} rows")

    # Merge UNCTAD if available
    if df_unctad_iso3 is not None:
        print("   Merging UNCTAD transport data...")

        # Select only UNCTAD columns we want to keep
        unctad_cols = ["exp_iso3", "imp_iso3", "year", "hs4", "exp_region", "imp_region"]
        unctad_transport_cols = [c for c in df_unctad_iso3.columns if c not in unctad_cols]
        unctad_merge_cols = unctad_cols + unctad_transport_cols

        df_unctad_select = df_unctad_iso3[
            [c for c in unctad_merge_cols if c in df_unctad_iso3.columns]
        ].copy()

        df_merged = df_merged.merge(
            df_unctad_select,
            left_on=["exp_iso3", "imp_iso3", "year", "hs4"],
            right_on=["exp_iso3", "imp_iso3", "year", "hs4"],
            how="left",
            suffixes=("", "_unctad"),
        )

        unctad_cols_in_merged = [c for c in unctad_transport_cols if c in df_merged.columns]
        matched_unctad = unctad_cols_in_merged[0] if unctad_cols_in_merged else None
        if matched_unctad:
            matched_unctad = df_merged[matched_unctad].notna().sum()
        else:
            matched_unctad = 0
        print(f"      UNCTAD matches: {matched_unctad:,} rows")

    # Restore original BACI year
    df_merged["year"] = year

    print(f"   Merged result: {len(df_merged):,} rows")

    # ---------------------------------------------------------
    # STEP 5: Backfill Missing Transport Data with Regional Aggregates
    # ---------------------------------------------------------
    print(">>> 5. Backfilling Missing Transport Data...")

    # Collect all transport columns
    # NOTE: this intentionally excludes the "Per-unit freight rate (US$/kg)_CONST_2017" column
    # that A_3c_UNCTAD_aggregation.py produces (constant-2017-USD backup rate) -- it's dropped by
    # design, not by oversight, so it never reaches A_3e/A_3f/model_inputs. See the matching note
    # in A_3c_UNCTAD_aggregation.py for what reviving it (and its EUR_CONST_2017 counterpart)
    # would require.
    all_transport_cols = []
    if oecd_transport_param in df_merged.columns:
        all_transport_cols.append(oecd_transport_param)
    if unctad_transport_param in df_merged.columns:
        all_transport_cols.append(unctad_transport_param)

    print(f"   Transport columns to backfill: {all_transport_cols}")

    # Try backfilling with OECD regional if available
    if df_oecd_regional is not None and oecd_transport_param in all_transport_cols:
        print("   Backfilling OECD data with regional aggregates...")
        df_merged = backfill_transport_costs(df_merged, oecd_transport_param, df_oecd_regional)

    # Try backfilling with UNCTAD regional if available
    if df_unctad_regional is not None and unctad_transport_param in all_transport_cols:
        print("   Backfilling UNCTAD data with regional aggregates...")
        df_merged = backfill_transport_costs(df_merged, unctad_transport_param, df_unctad_regional)

    # ---------------------------------------------------------
    # STEP 6: Clean Up and Save
    # ---------------------------------------------------------
    print(">>> 6. Cleaning Up and Reordering Columns...")

    # Remove redundant region columns (keep from BACI)
    cols_to_drop = [
        col for col in df_merged.columns if col.endswith("_oecd") or col.endswith("_unctad")
    ]
    df_merged = df_merged.drop(columns=cols_to_drop, errors="ignore")

    # Reorder columns logically
    cols_order = [
        "year",
        "imp_iso3",
        "imp_region",
        "exp_iso3",
        "exp_region",
        "hs4",
        "k",
        "q",
        "v",
        "FOB value (US$)",
    ]

    # Add all available transport columns
    for col in all_transport_cols:
        if col in df_merged.columns:
            cols_order.append(col)

    # Add any other transport-related columns (constant USD versions, etc.)
    other_cols = [
        col
        for col in df_merged.columns
        if "transport" in col.lower() or "freight" in col.lower() or "tariff" in col.lower()
    ]
    for col in other_cols:
        if col not in cols_order:
            cols_order.append(col)

    # Add remaining columns
    for col in df_merged.columns:
        if col not in cols_order:
            cols_order.append(col)

    cols_order = [col for col in cols_order if col in df_merged.columns]
    df_merged = df_merged[cols_order]

    print(f"   Final columns: {list(df_merged.columns)}")

    # Print summary of data sources
    if oecd_transport_param in df_merged.columns:
        oecd_coverage = df_merged[oecd_transport_param].notna().sum()
        print(
            f"   OECD transport coverage: {oecd_coverage:,} rows ({100*oecd_coverage/len(df_merged):.1f}%)"
        )

    if unctad_transport_param in df_merged.columns:
        unctad_coverage = df_merged[unctad_transport_param].notna().sum()
        print(
            f"   UNCTAD transport coverage: {unctad_coverage:,} rows ({100*unctad_coverage/len(df_merged):.1f}%)"
        )

    # ---------------------------------------------------------
    # STEP 7: Save Output
    # ---------------------------------------------------------
    print(">>> 7. Saving Merged Data...")

    out_file = Path(output_file)
    os.makedirs(out_file.parent, exist_ok=True)
    df_merged.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"   Saved: {out_file}")
    print(f"   File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"   Rows: {len(df_merged):,}")
    print("   Data sources: OECD and/or UNCTAD")

    if ensure_review_csv_exists(hs_chapter):
        print(
            f"   No manual-review CSV existed yet for HS{hs_chapter} -- created an "
            f"empty, header-only one at {default_review_csv_for_chapter(hs_chapter)}"
        )

    return out_file
