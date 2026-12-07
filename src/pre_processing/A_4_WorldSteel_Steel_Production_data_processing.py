# ======================
# 1. IMPORTING AND CONFIGURATION
# ======================

import pandas as pd
import re
from pathlib import Path
from typing import Optional, Dict
import sys

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

# Add repo root to path (for config and utils)
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

CONFIG = utils.get_config()

# ======================
# 2. HELPER FUNCTIONS
# ======================


def get_region_column(region_type: str) -> str:
    """
    Get the appropriate region column name for a given region type.

    Reads column mappings from config.yaml (region_column_mappings section).
    Falls back to checking additional_region_columns if not found.

    Args:
        region_type (str): Region type identifier (e.g., "REMIND", "ATLAS")

    Returns:
        str: Column name to use for regional aggregation

    Raises:
        ValueError: If region_type is not found in config
    """
    # First, try explicit region_column_mappings from config
    region_column_mappings = CONFIG.get("region_column_mappings", {})
    if region_type in region_column_mappings:
        return region_column_mappings[region_type]

    # If not found, try to derive from region_mappings
    # For REMIND, use RegionCode (the default/base column)
    if region_type == "REMIND":
        return "RegionCode"

    # For other types, look in region_mappings to find the suffix
    region_mappings = CONFIG.get("region_mappings", {})
    if region_type in region_mappings:
        mapping = region_mappings[region_type]
        # Get the suffix from exp_column (e.g., "exp_region_atlas" -> "atlas")
        exp_col = mapping.get("exp_column", "")
        if "_" in exp_col:
            suffix = exp_col.split("_")[-1]  # Get suffix after last underscore
            # Look up which source column has this suffix
            additional_region_columns = CONFIG.get("additional_region_columns", {})
            # Reverse the mapping: find source_col where value == suffix
            for src_col, s in additional_region_columns.items():
                if s == suffix:
                    return src_col

    # Fallback: use RegionCode
    return "RegionCode"


# ======================
# 3. STEP A_4a: ISO3-LEVEL PROCESSING (by category)
# ======================


def process_worldsteel_iso3_by_category(
    excel_file: str,
    region_map_file: str,
    output_iso3: str,
    category: str,
    start_year: Optional[int] = None,
    verbose: bool = True,
) -> Optional[str]:
    """
    Process a single WorldSteel production Excel file by category.

    Reads one category's Excel file, melts it to long format, maps countries
    to ISO3 codes and regions, and outputs ISO3-level parquet.

    Uses additional_region_columns from config.yaml to determine which region
    columns to include (e.g., ATLAS_CODE).

    Parameters:
    -----------
    excel_file : str
        Path to input Excel file (e.g., {category}_2023-10-23.xlsx)
    region_map_file : str
        Path to region mapping CSV file
    output_iso3 : str
        Path to output ISO3-level parquet file
    category : str
        Product category name (derived from filename or provided)
    start_year : int, optional
        Minimum year to include. Default: 2000
    verbose : bool
        Print progress messages

    Returns:
    --------
    str
        Path to output file, or None if processing failed
    """
    excel_file = Path(excel_file)
    output_iso3 = Path(output_iso3)

    year_threshold = start_year or 2000

    if not excel_file.exists():
        if verbose:
            print(f"Error: Excel file not found: {excel_file}")
        return None

    if verbose:
        print(f">>> Processing WorldSteel Production for category: {category}")
        print(f"    Input file: {excel_file.name}")
        print(f"    Output: {output_iso3}")

    try:
        # Load region mapping
        if verbose:
            print("    Loading region mapping...")
        region_df = utils.load_and_clean_region_map(region_map_file)

        # Create alias map for country name matching
        alias_map = utils.create_region_alias_map(region_df, clean_names=True)

        # Get additional region columns from config
        config = utils.get_config()
        additional_region_columns = config.get("additional_region_columns", {})

        # Read Excel (find header with "Country" keyword)
        if verbose:
            print("    Reading Excel file...")
        df = utils.read_excel_with_header(excel_file, header_keyword="Country")

        # Clean and rename country column
        df["Country"] = df["Country"].apply(utils.clean_string)
        df = df.rename(columns={"Country": "country"})

        # Filter year columns
        year_cols = utils.filter_year_columns(df, start_year=year_threshold)

        # Remove rows with all NaN in year columns
        df = df[~df[year_cols].isna().all(axis=1)].copy()

        # Convert year columns to numeric
        for c in year_cols:
            df[c] = pd.to_numeric(df[c], errors="coerce")

        # Melt to long format
        df_long = utils.melt_to_long_format(
            df,
            year_cols=year_cols,
            id_vars=["country"],
            value_var_name="quantity",
            year_var_name="Year",
        )

        # Drop NaN quantities
        df_long = df_long.dropna(subset=["quantity"])

        # Merge with region mapping to get iso3, RegionCode, and additional region columns
        # alias_map already has iso3, RegionCode, and any additional columns from config
        # Select all available region columns from alias_map
        available_region_cols = ["iso3", "RegionCode"] + [
            src_col for src_col in additional_region_columns.keys() if src_col in alias_map.columns
        ]
        columns_to_merge = ["country"] + available_region_cols

        df_mapped = df_long.merge(
            alias_map[columns_to_merge].drop_duplicates(subset=["country"]),
            on="country",
            how="left",
        )

        # Unmatched names are dropped in the regional aggregation (A_4b) -- report them, so
        # missing aliases (e.g. "Taiwan, China") don't silently remove production
        unmatched = df_mapped[df_mapped["iso3"].isna() & df_mapped["country"].notna()]
        if not unmatched.empty:
            lost = unmatched.groupby("country")["quantity"].sum().sort_values(ascending=False)
            print(
                f"    Warning: {len(lost)} country names without region mapping (summed over "
                f"all years, kt): {lost.round(0).to_dict()}"
            )

        # Add category column
        df_mapped["category"] = category

        if verbose:
            print(f"    Processed {len(df_mapped):,} rows")

        # Output: ISO3-level file
        output_iso3.parent.mkdir(parents=True, exist_ok=True)
        df_mapped.to_parquet(output_iso3, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_iso3}")
            print(f"    File size: {output_iso3.stat().st_size / 1024**2:.1f} MB")

        return str(output_iso3)

    except Exception as e:
        if verbose:
            print(f"    Error processing {excel_file.name}: {e}")
        return None


# ======================
# 3. STEP A_4b: REGIONAL AGGREGATION (combine all categories)
# ======================


def aggregate_worldsteel_to_regional(
    iso3_parquets: list,
    output_regional: str,
    output_regional_ext: Optional[str] = None,
    region_type: str = "REMIND",
    verbose: bool = True,
) -> Optional[str]:
    """
    Aggregate ISO3-level steel production files to regional level for a specific region type.

    Loads all ISO3 parquet files from Step A_4a, combines them,
    and aggregates by (Year, region_column, category) where region_column is determined
    from config.yaml based on the region_type.

    Parameters:
    -----------
    iso3_parquets : list
        List of paths to ISO3-level parquet files
    output_regional : str
        Path to output regional-level parquet file
    output_regional_ext : str, optional
        Path to additional copy of regional file (e.g., external repo)
    region_type : str
        Region type to aggregate by (e.g., "REMIND" or "ATLAS").
        The region column to use is determined by get_region_column() which reads
        from config.yaml (region_column_mappings or derived from region_mappings).
    verbose : bool
        Print progress messages

    Returns:
    --------
    str
        Path to output file, or None if aggregation failed
    """
    output_regional = Path(output_regional)

    # Get the appropriate region column from config
    region_col = get_region_column(region_type)

    if not iso3_parquets:
        if verbose:
            print("Error: No ISO3 parquet files provided")
        return None

    if verbose:
        print(
            f">>> Aggregating {len(iso3_parquets)} ISO3 files to regional level ({region_type})..."
        )

    try:
        # Load all ISO3 files
        dfs = []
        for iso3_file in iso3_parquets:
            iso3_path = Path(iso3_file)
            if iso3_path.exists():
                df = pd.read_parquet(iso3_path)
                dfs.append(df)
                if verbose:
                    print(f"    Loaded: {iso3_path.name} ({len(df):,} rows)")
            else:
                if verbose:
                    print(f"    Warning: File not found: {iso3_path.name}")

        if not dfs:
            if verbose:
                print("Error: No valid ISO3 files loaded")
            return None

        # Combine all dataframes
        combined_df = pd.concat(dfs, ignore_index=True)
        if verbose:
            print(f"    Total combined: {len(combined_df):,} rows")

        # Aggregate to regional level using the appropriate region column
        df_region_agg = (
            combined_df.dropna(subset=[region_col])
            .groupby(["Year", region_col, "category"], as_index=False)
            .agg(quantity=("quantity", "sum"))
        )

        if verbose:
            print(f"    After regional aggregation: {len(df_region_agg):,} rows")

        # Rename region column to just "region" for consistency
        df_region_agg = df_region_agg.rename(columns={region_col: "region"})

        # Output: Regional file
        output_regional.parent.mkdir(parents=True, exist_ok=True)
        df_region_agg.to_parquet(
            output_regional, index=False, compression="snappy", engine="pyarrow"
        )

        if verbose:
            print(f"    Saved: {output_regional}")
            print(f"    File size: {output_regional.stat().st_size / 1024**2:.1f} MB")

        # Also save to external repo if specified
        if output_regional_ext:
            output_regional_ext = Path(output_regional_ext)
            output_regional_ext.parent.mkdir(parents=True, exist_ok=True)
            df_region_agg.to_parquet(
                output_regional_ext, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved to external repo: {output_regional_ext}")

        return str(output_regional)

    except Exception as e:
        if verbose:
            print(f"    Error during aggregation: {e}")
        return None


# ======================
# 4. BACKWARD COMPATIBILITY (for testing only)
# ======================


def process_worldsteel_production_by_category_legacy(
    input_folder: Optional[Path] = None,
    mapping_file: Optional[Path] = None,
    output_folder: Optional[Path] = None,
    start_year: Optional[int] = None,
    verbose: bool = True,
) -> Dict[str, str]:
    """
    Legacy batch processing function (kept for backward compatibility).

    Processes all Excel files in a folder at once, outputs ISO3 and regional files.

    DEPRECATED: Use process_worldsteel_iso3_by_category() + aggregate_worldsteel_to_regional()
    """
    print("WARNING: Using legacy batch processing. Recommend switching to new workflow.")

    # Setup paths
    in_folder = input_folder or (Path.cwd() / "data" / "raw_data" / "World_Steel")
    map_path = mapping_file or (
        Path.cwd() / "data" / "processed_data" / "Remind_H12_unm49_iso3_region_mapping.csv"
    )
    out_folder = output_folder or (Path.cwd() / "data" / "processed_data")
    final_out_folder = output_folder or (Path.cwd() / "data" / "model_inputs")

    year_threshold = start_year or 2000

    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    final_out_folder = Path(final_out_folder)
    final_out_folder.mkdir(parents=True, exist_ok=True)
    in_folder = Path(in_folder)

    if verbose:
        print(">>> [LEGACY] Processing WorldSteel Production by Category")
        print(f"    Input folder: {in_folder}")
        print(f"    Mapping file: {map_path}")

    # Load region mapping
    region_df = utils.load_and_clean_region_map(map_path)
    alias_map = utils.create_region_alias_map(region_df, clean_names=True)

    # Process all Excel files
    all_dfs = []
    excel_files = list(in_folder.glob("*.xlsx"))
    excel_files = [
        f for f in excel_files if not re.search(r"(import|export)", f.name, re.IGNORECASE)
    ]

    if not excel_files:
        if verbose:
            print(f"    Warning: No .xlsx files found in {in_folder}")
        return {}

    for file_path in excel_files:
        try:
            if verbose:
                print(f"    Processing: {file_path.name}")

            df = utils.read_excel_with_header(file_path, header_keyword="Country")
            df["Country"] = df["Country"].apply(utils.clean_string)
            df = df.rename(columns={"Country": "country"})

            year_cols = utils.filter_year_columns(df, start_year=year_threshold)
            df = df[~df[year_cols].isna().all(axis=1)].copy()

            for c in year_cols:
                df[c] = pd.to_numeric(df[c], errors="coerce")

            df_long = utils.melt_to_long_format(
                df,
                year_cols=year_cols,
                id_vars=["country"],
                value_var_name="quantity",
                year_var_name="Year",
            )

            df_long = df_long.dropna(subset=["quantity"])

            df_mapped = df_long.merge(
                alias_map[["country", "iso3", "RegionCode"]], on="country", how="left"
            )

            stem = file_path.stem
            stem_no_year = re.sub(r"_20\d{2}.*$", "", stem)
            category = stem_no_year.split("_", 1)[1] if "_" in stem_no_year else "unknown"
            df_mapped["category"] = category

            all_dfs.append(df_mapped)

        except Exception as e:
            if verbose:
                print(f"    Error processing {file_path.name}: {e}")
            continue

    if not all_dfs:
        if verbose:
            print("    Error: No files processed successfully")
        return {}

    combined_df = pd.concat(all_dfs, ignore_index=True)

    out_file = out_folder / "A_4_steel_production_categorised_iso3.parquet"
    combined_df.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    df_region_agg = (
        combined_df.dropna(subset=["RegionCode"])
        .groupby(["Year", "RegionCode", "category"], as_index=False)
        .agg(quantity=("quantity", "sum"))
    )

    out_region = final_out_folder / "A_4_steel_production_categorised_region.parquet"
    df_region_agg.to_parquet(out_region, index=False, compression="snappy", engine="pyarrow")

    return {"country_file": str(out_file), "region_file": str(out_region)}
