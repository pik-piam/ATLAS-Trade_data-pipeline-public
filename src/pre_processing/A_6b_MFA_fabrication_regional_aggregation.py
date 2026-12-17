# ============================================================================
# A_6b: MFA Fabrication Regional Aggregation
# ============================================================================
"""
Regional aggregation of MFA fabrication data.

This module aggregates ISO3-level MFA fabrication data to regional level
for different region types (REMIND, ATLAS, etc.) based on config.yaml settings.
"""

import sys
from pathlib import Path
from typing import Optional
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

CONFIG = utils.get_config()

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================


def get_region_column(region_type: str) -> str:
    """
    Get the appropriate region column name for a given region type.

    For MFA data, the ISO3-level output from A_6 has columns like:
    - 'region' (from RegionCode)
    - 'region_atlas' (from ATLAS_CODE)

    This function returns the column name to use for aggregation.

    Args:
        region_type (str): Region type identifier (e.g., "REMIND", "ATLAS")

    Returns:
        str: Column name to use for regional aggregation
    """
    # Map region type to column name
    # For MFA, A_6 already creates region columns with suffixes
    column_map = {"REMIND": "region", "ATLAS": "region_atlas"}
    return column_map.get(region_type, "region")


def aggregate_mfa_to_regional(
    iso3_file: str,
    output_regional: str,
    output_regional_ext: Optional[str] = None,
    region_type: str = "REMIND",
    verbose: bool = True,
) -> Optional[str]:
    """
    Aggregate ISO3-level MFA fabrication data to regional level for a specific region type.

    Loads the ISO3-level MFA parquet file from A_6, and aggregates by Time and
    the appropriate region column based on region_type.

    Parameters:
    -----------
    iso3_file : str
        Path to ISO3-level MFA parquet file (output from A_6)
    output_regional : str
        Path to output regional-level parquet file
    output_regional_ext : str, optional
        Path to additional copy of regional file (e.g., external ATLAS-Trade repo)
    region_type : str
        Region type to aggregate by (e.g., "REMIND" or "ATLAS").
        The region column to use is determined by get_region_column().
    verbose : bool
        Print progress messages

    Returns:
    --------
    str
        Path to output file, or None if aggregation failed
    """
    iso3_file = Path(iso3_file)
    output_regional = Path(output_regional)

    # Get the appropriate region column from config
    region_col = get_region_column(region_type)

    if not iso3_file.exists():
        if verbose:
            print(f"Error: ISO3 file not found: {iso3_file}")
        return None

    if verbose:
        print(f">>> Aggregating MFA fabrication data to regional level ({region_type})...")
        print(f"    Input: {iso3_file}")
        print(f"    Region column: {region_col}")

    try:
        # Load ISO3-level MFA data
        if verbose:
            print("    Loading ISO3 data...")
        df = pd.read_parquet(iso3_file)

        if verbose:
            print(f"    Loaded {len(df):,} rows")
            print(f"    Columns: {list(df.columns)}")

        # Validate that the region column exists
        if region_col not in df.columns:
            available_cols = [c for c in df.columns if "region" in c.lower()]
            raise ValueError(
                f"Region column '{region_col}' not found in MFA data. "
                f"Available region columns: {available_cols}"
            )

        # Aggregate to regional level
        # Group by Time and region column, sum value_mt
        df_region_agg = (
            df.dropna(subset=[region_col])
            .groupby(["Time", region_col], as_index=False)
            .agg(value_mt=("value_mt", "sum"))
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
            import traceback

            traceback.print_exc()
        return None
