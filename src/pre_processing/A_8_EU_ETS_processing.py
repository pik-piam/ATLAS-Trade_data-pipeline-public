# ============================================================================
# A_8: EU ETS Price Projections Processing
# ============================================================================
"""
Process EU ETS price projections data from Excel.

This module reads the EU ETS price projections Excel file, processes it to:
1. Filter to the specified year range (2023-2050)
2. Map regions to REMIND region codes
3. Average multiple CO2-price values for the same region/year/bound triplet
4. Ensure all REMIND regions are included (with empty values if no data)
5. Save as parquet file

Input: EU-ETS-price_projections.xlsx with columns: region, year, CO2-price, Bound, currency, ...
Output: Parquet file with columns: Region, year, Bound, CO2_price, currency, cbam_factor
"""

import sys
from pathlib import Path
from typing import Optional
import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))
# --- PATH SETUP END ---


def load_and_process_cbam_factor_data(
    cbam_factor_file: str, start_year: int, end_year: int, verbose: bool = True
) -> Optional[pd.DataFrame]:
    """
    Load and process CBAM factor data from Excel.

    Args:
        cbam_factor_file: Path to free-allocations-cbam-factor.xlsx
        start_year: Start year for filtering (inclusive)
        end_year: End year for filtering (inclusive)
        verbose: Print progress messages

    Returns:
        DataFrame with region, year, cbam_factor columns
    """
    cbam_factor_file = Path(cbam_factor_file)

    if not cbam_factor_file.exists():
        if verbose:
            print(f"    Warning: CBAM factor file not found: {cbam_factor_file}")
        return None

    if verbose:
        print(f"    Loading CBAM factor data: {cbam_factor_file}")

    try:
        # Read Excel file
        df = pd.read_excel(cbam_factor_file)

        if verbose:
            print(f"    Loaded {len(df):,} rows, {len(df.columns):,} columns")

        # Select only the columns we need
        selected_cols = ["region", "year", "cbam-factor"]
        available_cols = [c for c in selected_cols if c in df.columns]
        df = df[available_cols].copy()

        # Filter to year range
        df = df[(df["year"] >= start_year) & (df["year"] <= end_year)].copy()

        if verbose:
            print(f"    After year filtering: {len(df):,} rows")

        # Convert to proper types
        df["year"] = pd.to_numeric(df["year"], errors="coerce").astype(int)
        df["cbam-factor"] = pd.to_numeric(df["cbam-factor"], errors="coerce")
        df["region"] = df["region"].str.strip().str.upper()

        # Map EUR to REMIND EUR region (the file only has EUR)
        df["Region"] = df["region"].replace({"EUR": "EUR"})

        # Drop rows with invalid regions
        df = df[df["Region"].notna()].copy()

        # Rename columns
        df = df.rename(columns={"cbam-factor": "cbam_factor"})

        if verbose:
            print(f"    Processed CBAM factor data: {len(df):,} rows")
            print(f"    Regions: {df['Region'].unique().tolist()}")
            print(f"    Years: {sorted(df['year'].unique().tolist())}")

        return df[["Region", "year", "cbam_factor"]]

    except Exception as e:
        if verbose:
            print(f"    Error loading CBAM factor data: {e}")
            import traceback

            traceback.print_exc()
        return None


def load_and_process_ets_data(
    input_file: str, region_mapping_file: str, start_year: int, end_year: int, verbose: bool = True
) -> Optional[pd.DataFrame]:
    """
    Load and process EU ETS price projections data.

    Args:
        input_file: Path to EU ETS price projections Excel file
        region_mapping_file: Path to REMIND region mapping CSV file
        start_year: Start year for filtering (inclusive)
        end_year: End year for filtering (inclusive)
        verbose: Print progress messages

    Returns:
        DataFrame with processed ETS data
    """
    input_file = Path(input_file)
    region_mapping_file = Path(region_mapping_file)

    if not input_file.exists():
        if verbose:
            print(f"    Error: ETS input file not found: {input_file}")
        return None

    if not region_mapping_file.exists():
        if verbose:
            print(f"    Error: Region mapping file not found: {region_mapping_file}")
        return None

    if verbose:
        print(f"    Loading ETS data: {input_file}")

    try:
        # Read Excel file
        df = pd.read_excel(input_file)

        if verbose:
            print(f"    Loaded {len(df):,} rows, {len(df.columns):,} columns")
            print(f"    Columns: {list(df.columns)}")

        # Select only the columns we need
        # From inspection: region, year, CO2-price, Bound, currency
        selected_cols = ["region", "year", "CO2-price", "Bound", "currency"]
        available_cols = [c for c in selected_cols if c in df.columns]
        df = df[available_cols].copy()

        # Filter to year range
        df = df[(df["year"] >= start_year) & (df["year"] <= end_year)].copy()

        if verbose:
            print(f"    After year filtering: {len(df):,} rows")

        # Clean up Bound column - remove NaN values
        df = df.dropna(subset=["Bound"]).copy()

        # Convert to proper types
        df["year"] = pd.to_numeric(df["year"], errors="coerce").astype(int)
        df["CO2-price"] = pd.to_numeric(df["CO2-price"], errors="coerce")
        df["Bound"] = df["Bound"].str.strip().str.upper()
        df["region"] = df["region"].str.strip().str.upper()
        if "currency" in df.columns:
            df["currency"] = df["currency"].str.strip().str.upper()

        # Load region mapping
        if verbose:
            print(f"    Loading region mapping: {region_mapping_file}")
        region_map_df = pd.read_csv(region_mapping_file)

        # Get the list of valid REMIND regions (RegionCode column)
        valid_remind_regions = region_map_df["RegionCode"].unique().tolist()

        if verbose:
            print(f"    Valid REMIND regions: {valid_remind_regions}")

        # Map source regions to REMIND regions
        # We need to map the regions in the ETS file to REMIND RegionCode
        # The ETS file has regions like: EUR, GBR, MEX, KOR, CHA, CAN, USA
        # The REMIND regions are: LAM, CHA, JPN, USA, IND, MEA, SSA, REF, CAZ, EUR, OAS, NEU

        # Create a mapping from ISO3 or region codes to REMIND RegionCode
        # First, try to match directly
        iso_to_remind = dict(zip(region_map_df["iso3"], region_map_df["RegionCode"]))

        # Also check if any ETS regions directly match REMIND RegionCode
        # For example, EUR, CHA, USA might be direct matches

        # Build the mapping for ETS regions
        ets_region_mapping = {}

        # Direct matches (ETS region code = REMIND RegionCode)
        for region in df["region"].unique():
            if region in valid_remind_regions:
                ets_region_mapping[region] = region
            # Check if it's an ISO3 code that maps to a REMIND region
            elif region in iso_to_remind:
                ets_region_mapping[region] = iso_to_remind[region]
            # Special cases
            elif region == "GBR":
                # GBR is UK, which maps to EUR in REMIND
                ets_region_mapping[region] = "EUR"
            elif region == "CAN":
                # CAN is Canada, which maps to CAZ in REMIND
                ets_region_mapping[region] = "CAZ"
            elif region == "KOR":
                # KOR is South Korea, check mapping
                if "KOR" in iso_to_remind:
                    ets_region_mapping[region] = iso_to_remind["KOR"]
                else:
                    ets_region_mapping[region] = "OAS"  # Default to Other Asia
            elif region == "MEX":
                # MEX is Mexico, which maps to LAM
                if "MEX" in iso_to_remind:
                    ets_region_mapping[region] = iso_to_remind["MEX"]
                else:
                    ets_region_mapping[region] = "LAM"  # Latin America
            else:
                # Skip regions we can't map
                if verbose:
                    print(
                        f"    Warning: Cannot map region {region} to REMIND region, will be excluded"
                    )
                ets_region_mapping[region] = None

        # Filter out regions that couldn't be mapped
        df["REMIND_Region"] = df["region"].map(ets_region_mapping)
        df = df[df["REMIND_Region"].notna()].copy()

        if verbose:
            print(f"    After region mapping: {len(df):,} rows")
            print(f"    Mapped regions: {df['REMIND_Region'].unique().tolist()}")

        # Group by REMIND_Region, year, Bound and take mean of CO2-price
        # (currency is carried along via "first" -- it's constant within each group today,
        # since every row in the source file is EUR)
        agg_funcs = {"CO2-price": "mean"}
        if "currency" in df.columns:
            agg_funcs["currency"] = "first"
        df_grouped = df.groupby(["REMIND_Region", "year", "Bound"], as_index=False).agg(agg_funcs)

        if verbose:
            print(f"    After grouping and averaging: {len(df_grouped):,} rows")

        # Rename columns to match desired output
        df_grouped = df_grouped.rename(
            columns={"REMIND_Region": "Region", "CO2-price": "CO2_price"}
        )

        # Ensure all REMIND regions are present
        # Create a complete DataFrame with all region/year/bound combinations
        all_regions = valid_remind_regions
        all_years = list(range(start_year, end_year + 1))
        # Use the bounds that actually exist in the data
        all_bounds = df_grouped["Bound"].unique().tolist()

        # Create a multi-index of all combinations
        import itertools

        all_combinations = list(itertools.product(all_regions, all_years, all_bounds))
        complete_df = pd.DataFrame(all_combinations, columns=["Region", "year", "Bound"])

        # Merge with actual data
        complete_df = complete_df.merge(df_grouped, on=["Region", "year", "Bound"], how="left")

        # Sort by Region, year, Bound
        complete_df = complete_df.sort_values(["Region", "year", "Bound"]).reset_index(drop=True)

        if verbose:
            print(f"    Final DataFrame: {len(complete_df):,} rows")
            print(f"    Regions: {complete_df['Region'].unique().tolist()}")
            print(f"    Years: {complete_df['year'].unique().tolist()}")
            print(f"    Bounds: {complete_df['Bound'].unique().tolist()}")
            if "currency" in complete_df.columns:
                print(f"    Currencies: {complete_df['currency'].dropna().unique().tolist()}")

        return complete_df

    except Exception as e:
        if verbose:
            print(f"    Error loading and processing ETS data: {e}")
            import traceback

            traceback.print_exc()
        return None


def process_ets_data(
    input_file: str,
    region_mapping_file: str,
    cbam_factor_file: str,
    output_file: str,
    output_file_ext: Optional[str] = None,
    config_path: str = "config.yaml",
    verbose: bool = True,
) -> Optional[str]:
    """
    Main processing function for EU ETS price projections and CBAM factor data.

    Args:
        input_file: Path to EU ETS price projections Excel file
        region_mapping_file: Path to REMIND region mapping CSV file
        cbam_factor_file: Path to free-allocations-cbam-factor.xlsx
        output_file: Path to output parquet file
        output_file_ext: Optional path to external copy
        config_path: Path to config.yaml file
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    output_file = Path(output_file)

    if verbose:
        print(">>> A_8: Processing EU ETS Price Projections and CBAM Factor")

    try:
        # Load configuration
        config_file = Path(config_path)
        if not config_file.exists():
            if verbose:
                print(f"    Warning: Config file not found: {config_file}")
            config = {}
        else:
            with open(config_file, "r") as f:
                config = yaml.safe_load(f) or {}

        # Get ETS configuration
        ets_config = config.get("ets", {})
        start_year = ets_config.get("years", {}).get("start", 2023)
        end_year = ets_config.get("years", {}).get("end", 2050)

        if verbose:
            print(f"    Year range: {start_year} - {end_year}")

        # Process the ETS price data
        ets_df = load_and_process_ets_data(
            input_file=input_file,
            region_mapping_file=region_mapping_file,
            start_year=start_year,
            end_year=end_year,
            verbose=verbose,
        )

        if ets_df is None:
            return None

        # Process the CBAM factor data
        cbam_factor_df = load_and_process_cbam_factor_data(
            cbam_factor_file=cbam_factor_file,
            start_year=start_year,
            end_year=end_year,
            verbose=verbose,
        )

        # Merge CBAM factor into ETS data
        # The CBAM factor should be the same for all bounds
        # So we need to merge on Region and year, and repeat the cbam_factor for each bound
        if cbam_factor_df is not None and not cbam_factor_df.empty:
            if verbose:
                print("    Merging CBAM factor data...")

            # Merge on Region and year (left join to keep all ETS data)
            result_df = pd.merge(ets_df, cbam_factor_df, on=["Region", "year"], how="left")

            if verbose:
                print(f"    After merge: {len(result_df):,} rows")
                print(f"    Columns: {result_df.columns.tolist()}")
        else:
            if verbose:
                print("    No CBAM factor data to merge")
            result_df = ets_df

        # Ensure output directory exists
        output_file = Path(output_file)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        # Save as parquet
        result_df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {output_file.stat().st_size / 1024**2:.1f} MB")

        # Also save to external repo if specified
        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            result_df.to_parquet(
                output_file_ext, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved to external repo: {output_file_ext}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error in process_ets_data: {e}")
            import traceback

            traceback.print_exc()
        return None


if __name__ == "__main__":
    # For standalone testing
    import argparse

    parser = argparse.ArgumentParser(
        description="Process EU ETS price projections and CBAM factor data"
    )
    parser.add_argument(
        "--input-file", type=str, required=True, help="Path to EU ETS price projections Excel file"
    )
    parser.add_argument(
        "--region-mapping", type=str, required=True, help="Path to REMIND region mapping CSV file"
    )
    parser.add_argument(
        "--cbam-factor-file",
        type=str,
        required=True,
        help="Path to free-allocations-cbam-factor.xlsx",
    )
    parser.add_argument(
        "--output-file", type=str, required=True, help="Path to output parquet file"
    )
    parser.add_argument(
        "--output-file-ext", type=str, default=None, help="Optional path to external copy"
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config.yaml",
        help="Path to config.yaml file (default: config.yaml)",
    )
    args = parser.parse_args()

    result = process_ets_data(
        input_file=args.input_file,
        region_mapping_file=args.region_mapping,
        cbam_factor_file=args.cbam_factor_file,
        output_file=args.output_file,
        output_file_ext=args.output_file_ext,
        config_path=args.config,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Created EU ETS price projections data")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not process EU ETS data")
        sys.exit(1)
