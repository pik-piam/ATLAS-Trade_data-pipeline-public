# ============================================================================
# A_6: MFA Fabrication Data Processing
# ============================================================================
"""
Process MFA fabrication market data.

This module reads the fabrication market CSV, validates it, converts units
from t to Mt, and saves as parquet.
"""

import os
import sys
from pathlib import Path

import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# --- PATH SETUP END ---


def process_fabrication_data(
    input_file: str,
    output_file: str,
    region_map: str = None,
    region_col: str = "RegionCode",
    region_resolution: str = "iso3",
    verbose: bool = True,
) -> str | None:
    """
    Process MFA fabrication market data.

    Args:
        input_file: Path to input fabrication CSV file
        output_file: Path to output parquet file
        region_map: Path to region mapping CSV file (optional). With region_resolution
            'iso3' it maps the ISO3 'Region' codes to region columns; with 'H12' it is only
            used to check that 'Region' holds the REMIND regions of region_col.
        region_col: Region column to use for mapping (default "RegionCode")
        region_resolution: Region resolution of the MFA data, "iso3" or "H12"
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    input_file = Path(input_file)
    output_file = Path(output_file)

    if not input_file.exists():
        if verbose:
            print(f"Error: Fabrication file not found: {input_file}")
        return None

    if verbose:
        print(">>> Processing MFA Fabrication Data")
        print(f"    Input: {input_file}")
        print(f"    Output: {output_file}")

    try:
        # Read fabrication data
        if verbose:
            print("    Reading fabrication data...")
        df = pd.read_csv(input_file)

        if verbose:
            print(f"    Loaded {len(df):,} rows")
            print(f"    Columns: {list(df.columns)}")
            print(f"    Time range: {df['Time'].min()} - {df['Time'].max()}")
            print(f"    Regions: {len(df['Region'].unique())}")

        # Data validation
        if verbose:
            print("\n    Data validation:")
            print(f"    - Missing values: {df.isnull().sum().sum()}")
            print(f"    - Duplicate rows: {df.duplicated().sum()}")

        if region_resolution not in ("iso3", "H12"):
            raise ValueError(
                f"region_resolution must be 'iso3' or 'H12', got '{region_resolution}'"
            )

        if region_resolution == "H12":
            # MFA data is already at REMIND region resolution
            df["Region"] = df["Region"].astype(str).str.strip().str.upper()
            if region_map and region_col:
                utils.validate_remind_regions(df["Region"], region_map, region_col)
            df["region"] = df["Region"]
        # Add regional mappings if region_map is provided
        elif region_map and region_col:
            if verbose:
                print(f"\n    Adding regional mappings (using {region_col})...")

            # Load region mapping
            df_regions = utils.load_and_clean_region_map(region_map)

            # For MFA data, the 'Region' column contains ISO3 codes
            # Normalize to uppercase for matching
            df["Region"] = df["Region"].astype(str).str.strip().str.upper()
            df_regions["iso3"] = df_regions["iso3"].astype(str).str.strip().str.upper()

            # Select only the columns we need from region mapping
            # Primary region column + any additional region columns from config
            config = utils.get_config()
            additional_region_columns = config.get("additional_region_columns", {})
            additional_src_cols = [
                src_col
                for src_col in additional_region_columns.keys()
                if src_col in df_regions.columns
            ]

            region_cols_to_merge = ["iso3", region_col] + additional_src_cols
            region_cols_to_merge = [c for c in region_cols_to_merge if c in df_regions.columns]
            df_regions_subset = df_regions[region_cols_to_merge].drop_duplicates(subset=["iso3"])

            # Merge with MFA data on Region (iso3) column
            df = df.merge(
                df_regions_subset.rename(columns={"iso3": "Region", region_col: "region"}),
                on="Region",
                how="left",
            )

            unmatched = sorted(df.loc[df["region"].isna(), "Region"].unique())
            if unmatched:
                raise ValueError(
                    f"{len(unmatched)} MFA regions are not ISO3 codes of the region mapping: "
                    f"{unmatched}. The MFA data is expected to be at ISO3 region resolution."
                )

            # Rename additional columns: ATLAS_CODE -> region_atlas, etc.
            for src_col in additional_src_cols:
                if src_col in df.columns:
                    suffix = additional_region_columns[src_col]
                    new_name = f"region_{suffix}"
                    df = df.rename(columns={src_col: new_name})

            if verbose:
                added_cols = [
                    c
                    for c in df.columns
                    if c not in ["Time", "Region", "value", "value_mt", "unit"]
                ]
                print(f"    Added region columns: {added_cols}")
        else:
            raise ValueError("region_resolution 'iso3' requires a region_map")

        # Convert from t to Mt (divide by 1e6)
        if verbose:
            print("\n    Converting units from t to Mt...")
        df["value_mt"] = df["value"] / 1e6
        df["unit"] = "Mt"

        if verbose:
            print(f"    Value range (Mt): {df['value_mt'].min():.2f} - {df['value_mt'].max():.2f}")

        # Ensure output directory exists
        output_file.parent.mkdir(parents=True, exist_ok=True)

        # Save as parquet
        if verbose:
            print("    Saving to parquet...")
        df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {os.path.getsize(output_file) / 1024**2:.1f} MB")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error processing fabrication data: {e}")
            import traceback

            traceback.print_exc()
        return None


if __name__ == "__main__":
    # For standalone testing
    import argparse

    parser = argparse.ArgumentParser(description="Process MFA fabrication data")
    parser.add_argument(
        "--input-file", type=str, required=True, help="Path to input fabrication CSV file"
    )
    parser.add_argument(
        "--region-map", type=str, default=None, help="Path to region mapping CSV file (optional)"
    )
    parser.add_argument(
        "--region-col", type=str, default="RegionCode", help="Region column to use for mapping"
    )
    parser.add_argument(
        "--region-resolution",
        type=str,
        default="iso3",
        choices=["iso3", "H12"],
        help="Region resolution of the MFA data",
    )
    parser.add_argument(
        "--output-file", type=str, required=True, help="Path to output parquet file"
    )
    args = parser.parse_args()

    process_fabrication_data(
        input_file=args.input_file,
        region_map=args.region_map,
        region_col=args.region_col,
        region_resolution=args.region_resolution,
        output_file=args.output_file,
        verbose=True,
    )
