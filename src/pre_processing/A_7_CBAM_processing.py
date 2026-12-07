# ============================================================================
# A_7: CBAM CO2 Intensity and REMIND Shares Merging
# ============================================================================
"""
Merge CBAM CO2 intensity data (time-invariant) with REMIND share data (time-variant).

This module takes:
- CBAM CO2 intensity data (from CSV): region, SCRAP-EAF, DRI-EAF, BF-BOF, default
- REMIND share data (from A_5b parquet): scenario, Year, remind_region,
  DRI_Share, SCRAP_Share, BF_BOF_Share

And produces a tidy parquet file with:
- REGION, Year, Scenario
- CO2 intensity columns for each technology (time-invariant)
- Share columns from REMIND (time-variant)
- Derived columns: SCRAP_BOF_Share, SCRAP_new_Share, BF_BOF_new_Share
- Weighted_CO2_intensity: (SCRAP_new_Share * SCRAP_EAF_intensity) +
                         (BF_BOF_new_Share * BF_BOF_intensity)

All data is in tidy format (one row per REGION, Year, Scenario combination).
"""

import sys
from pathlib import Path
from typing import Optional, Dict
import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# --- PATH SETUP END ---


def load_cbam_data(cbam_file: str, config: dict, verbose: bool = True) -> Optional[pd.DataFrame]:
    """
    Load and process CBAM CO2 intensity data.

    Args:
        cbam_file: Path to CBAM CSV file
        config: Configuration dictionary with cbam settings
        verbose: Print progress messages

    Returns:
        DataFrame with CBAM data in tidy format
    """
    cbam_file = Path(cbam_file)

    if not cbam_file.exists():
        if verbose:
            print(f"    Error: CBAM file not found: {cbam_file}")
        return None

    if verbose:
        print(f"    Loading CBAM data: {cbam_file}")

    try:
        # Read CSV
        df = pd.read_csv(cbam_file)

        # Get configuration
        region_col = config.get("cbam", {}).get("region_column", "region")
        technologies = config.get("cbam", {}).get(
            "technologies", ["SCRAP-EAF", "DRI-EAF", "BF-BOF", "default"]
        )

        if verbose:
            print(f"    Loaded {len(df):,} rows, {len(df.columns):,} columns")
            print(f"    Columns: {list(df.columns)}")

        # Select only the columns we need
        # We want: region column + technology columns
        selected_cols = [region_col] + technologies

        # Filter to only keep columns that exist
        available_cols = [c for c in selected_cols if c in df.columns]
        df = df[available_cols]

        # Rename region column to REGION (standardized)
        df = df.rename(columns={region_col: "REGION"})

        # Standardize region names to match REMIND convention
        # Convert to uppercase first for consistency, then map special cases
        df["REGION"] = df["REGION"].str.upper()

        # Map special region names to match REMIND naming convention
        # CBAM uses "global" or "WORLD" but REMIND uses "World"
        region_mapping = {"GLOBAL": "World", "WORLD": "World"}
        df["REGION"] = df["REGION"].replace(region_mapping)

        # Clean up: remove rows with missing region
        df = df.dropna(subset=["REGION"])

        # Ensure all technology columns are numeric
        for tech in technologies:
            if tech in df.columns:
                df[tech] = pd.to_numeric(df[tech], errors="coerce")

        if verbose:
            print(f"    Selected columns: {list(df.columns)}")
            print(f"    Unique regions: {len(df['REGION'].unique())}")

        return df

    except Exception as e:
        if verbose:
            print(f"    Error loading CBAM data: {e}")
            import traceback

            traceback.print_exc()
        return None


def load_remind_data(remind_file: str, verbose: bool = True) -> Optional[pd.DataFrame]:
    """
    Load REMIND share data from A_5b output.

    Args:
        remind_file: Path to REMIND parquet file
        verbose: Print progress messages

    Returns:
        DataFrame with REMIND share data
    """
    remind_file = Path(remind_file)

    if not remind_file.exists():
        if verbose:
            print(f"    Error: REMIND file not found: {remind_file}")
        return None

    if verbose:
        print(f"    Loading REMIND data: {remind_file}")

    try:
        df = pd.read_parquet(remind_file)

        if verbose:
            print(f"    Loaded {len(df):,} rows, {len(df.columns):,} columns")
            print(f"    Columns: {list(df.columns)}")

        # Rename columns to match expected format
        # Expected: scenario, Year, remind_region, DRI_Share, SCRAP_Share, BF_BOF_Share
        df = df.rename(columns={"remind_region": "REGION", "scenario": "Scenario"})

        # Ensure we have the required columns
        required_cols = ["REGION", "Year", "Scenario", "SCRAP_Share", "BF_BOF_Share"]
        missing = [c for c in required_cols if c not in df.columns]
        if missing:
            if verbose:
                print(f"    Error: Missing required columns: {missing}")
            return None

        # Convert Year to int
        df["Year"] = pd.to_numeric(df["Year"], errors="coerce").astype(int)

        # Ensure share columns are numeric
        df["SCRAP_Share"] = pd.to_numeric(df["SCRAP_Share"], errors="coerce")
        df["BF_BOF_Share"] = pd.to_numeric(df["BF_BOF_Share"], errors="coerce")

        if verbose:
            print(f"    Scenarios: {df['Scenario'].unique().tolist()}")
            print(f"    Year range: {df['Year'].min()} - {df['Year'].max()}")

        return df

    except Exception as e:
        if verbose:
            print(f"    Error loading REMIND data: {e}")
            import traceback

            traceback.print_exc()
        return None


def merge_data(
    cbam_df: pd.DataFrame, remind_df: pd.DataFrame, verbose: bool = True
) -> Optional[pd.DataFrame]:
    """
    Merge CBAM CO2 intensity data with REMIND share data.

    The merge creates a tidy format with one row per REGION, Year, Scenario combination.
    CBAM data (time-invariant) is repeated for each year and scenario.

    Args:
        cbam_df: CBAM CO2 intensity data (columns: REGION, tech1, tech2, ...)
        remind_df: REMIND share data (columns: REGION, Year, Scenario, shares...)
        verbose: Print progress messages

    Returns:
        Merged DataFrame with all required columns
    """
    if verbose:
        print("    Merging CBAM and REMIND data...")

    try:
        # First, merge on REGION
        merged = pd.merge(remind_df, cbam_df, on="REGION", how="left")

        if verbose:
            print(f"    Merged table: {len(merged):,} rows")
            print(f"    Columns after merge: {list(merged.columns)}")

        # Calculate derived columns

        # 1. SCRAP_BOF_Share = SCRAP_Share + BF_BOF_Share
        merged["SCRAP_BOF_Share"] = merged["SCRAP_Share"] + merged["BF_BOF_Share"]

        # 2. SCRAP_new_Share = SCRAP_Share / SCRAP_BOF_Share
        #    (normalized share within SCRAP+BOF group)
        merged["SCRAP_new_Share"] = merged["SCRAP_Share"] / merged["SCRAP_BOF_Share"]

        # 3. BF_BOF_new_Share = BF_BOF_Share / SCRAP_BOF_Share
        merged["BF_BOF_new_Share"] = merged["BF_BOF_Share"] / merged["SCRAP_BOF_Share"]

        # 4. Weighted_CO2_intensity =
        #    (SCRAP_new_Share * SCRAP-EAF_intensity) + (BF_BOF_new_Share * BF-BOF_intensity)
        scrap_intensity_col = "SCRAP-EAF"
        bf_intensity_col = "BF-BOF"

        if scrap_intensity_col in merged.columns and bf_intensity_col in merged.columns:
            merged["Weighted_CO2_intensity"] = (
                merged["SCRAP_new_Share"] * merged[scrap_intensity_col]
                + merged["BF_BOF_new_Share"] * merged[bf_intensity_col]
            )
        else:
            if verbose:
                print("    Warning: Missing intensity columns for weighted calculation")
                print(f"    Available: {list(merged.columns)}")
            merged["Weighted_CO2_intensity"] = None

        # Reorder columns for clarity
        final_cols = [
            "REGION",
            "Year",
            "Scenario",
            # CO2 intensity columns (time-invariant)
            "SCRAP-EAF",
            "DRI-EAF",
            "BF-BOF",
            "default",
            # Share columns (time-variant)
            "DRI_Share",
            "SCRAP_Share",
            "BF_BOF_Share",
            # Derived columns
            "SCRAP_BOF_Share",
            "SCRAP_new_Share",
            "BF_BOF_new_Share",
            "Weighted_CO2_intensity",
        ]

        # Only include columns that exist
        final_cols = [c for c in final_cols if c in merged.columns]
        merged = merged[final_cols]

        # Sort by REGION, Year, Scenario
        merged = merged.sort_values(["REGION", "Year", "Scenario"]).reset_index(drop=True)

        if verbose:
            print(f"    Final table: {len(merged):,} rows, {len(merged.columns):,} columns")

        return merged

    except Exception as e:
        if verbose:
            print(f"    Error during merge: {e}")
            import traceback

            traceback.print_exc()
        return None


def process_cbam_merge(
    cbam_file: str,
    remind_file: str,
    output_file: str,
    output_file_ext: Optional[str] = None,
    config_path: str = "config.yaml",
    verbose: bool = True,
) -> Optional[str]:
    """
    Main processing function to merge CBAM and REMIND data.

    Args:
        cbam_file: Path to CBAM CO2 intensity CSV file
        remind_file: Path to REMIND share data parquet file
        output_file: Path to output merged parquet file
        config_path: Path to config.yaml file
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    output_file = Path(output_file)

    if verbose:
        print(">>> A_7: Merging CBAM CO2 intensities with REMIND shares")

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

        # Load CBAM data
        cbam_df = load_cbam_data(cbam_file, config, verbose)
        if cbam_df is None:
            return None

        # Load REMIND data
        remind_df = load_remind_data(remind_file, verbose)
        if remind_df is None:
            return None

        # Merge data
        merged = merge_data(cbam_df, remind_df, verbose)
        if merged is None:
            return None

        # Ensure output directory exists
        output_file = Path(output_file)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        # Save as parquet
        merged.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {output_file.stat().st_size / 1024**2:.1f} MB")

        # Also save to external repo if specified
        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            merged.to_parquet(output_file_ext, index=False, compression="snappy", engine="pyarrow")
            if verbose:
                print(f"    Saved to external repo: {output_file_ext}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error in process_cbam_merge: {e}")
            import traceback

            traceback.print_exc()
        return None


def expand_to_atlas_regions(
    remind_level_file: str,
    atlas_to_remind_map: Dict[str, str],
    output_file: str,
    output_file_ext: Optional[str] = None,
    verbose: bool = True,
) -> Optional[str]:
    """
    Build a mirrored ATLAS-region output by broadcasting each REMIND region's
    row (CO2 intensities + shares + weighted intensity) to its child ATLAS
    regions, per a pragmatic hardcoded mapping (config.yaml:
    atlas_region_mirror.mapping).

    Args:
        remind_level_file: Path to the A_7 REMIND-level merged parquet output
        atlas_to_remind_map: Dict mapping ATLAS region code -> REMIND region code
        output_file: Path to output ATLAS-mirrored parquet file
        output_file_ext: Optional path to external copy (e.g., ATLAS-Trade repo)
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    remind_level_file = Path(remind_level_file)
    output_file = Path(output_file)

    try:
        if not remind_level_file.exists():
            if verbose:
                print(f"    Error: REMIND-level file not found: {remind_level_file}")
            return None

        if verbose:
            print(f"    Loading: {remind_level_file.name}")

        df = pd.read_parquet(remind_level_file)

        expanded = utils.expand_regions_via_mapping(
            df, atlas_to_remind_map, coarse_col="REGION", fine_col="ATLAS_REGION"
        )

        final_cols = [
            "ATLAS_REGION",
            "REGION",
            "Year",
            "Scenario",
            "SCRAP-EAF",
            "DRI-EAF",
            "BF-BOF",
            "default",
            "DRI_Share",
            "SCRAP_Share",
            "BF_BOF_Share",
            "SCRAP_BOF_Share",
            "SCRAP_new_Share",
            "BF_BOF_new_Share",
            "Weighted_CO2_intensity",
        ]
        final_cols = [c for c in final_cols if c in expanded.columns]
        expanded = expanded[final_cols]
        expanded = expanded.sort_values(["ATLAS_REGION", "Year", "Scenario"]).reset_index(drop=True)

        if verbose:
            print(f"    Expanded table: {len(expanded):,} rows")

        output_file.parent.mkdir(parents=True, exist_ok=True)
        expanded.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {output_file.stat().st_size / 1024**2:.1f} MB")

        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            expanded.to_parquet(
                output_file_ext, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved external copy: {output_file_ext}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error during ATLAS expansion: {e}")
            import traceback

            traceback.print_exc()
        return None


if __name__ == "__main__":
    # For standalone testing
    import argparse

    parser = argparse.ArgumentParser(description="Merge CBAM CO2 intensities with REMIND shares")
    parser.add_argument(
        "--cbam-file", type=str, required=True, help="Path to CBAM CO2 intensity CSV file"
    )
    parser.add_argument(
        "--remind-file", type=str, required=True, help="Path to REMIND share data parquet file"
    )
    parser.add_argument(
        "--output-file", type=str, required=True, help="Path to output merged parquet file"
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config.yaml",
        help="Path to config.yaml file (default: config.yaml)",
    )
    args = parser.parse_args()

    result = process_cbam_merge(
        cbam_file=args.cbam_file,
        remind_file=args.remind_file,
        output_file=args.output_file,
        config_path=args.config,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Created merged CBAM-REMIND data")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not merge CBAM and REMIND data")
        sys.exit(1)
