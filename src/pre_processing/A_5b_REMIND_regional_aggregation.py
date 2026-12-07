# ============================================================================
# A_5b: REMIND Regional Aggregation
# ============================================================================
"""
Combine REMIND scenario steel data files into a regional consolidated table.

This module takes the scenario-specific parquet files from A_5a and combines
them into a single regional table with all scenarios, suitable for model inputs.
"""

import sys
from pathlib import Path
from typing import Optional, List, Dict
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# --- PATH SETUP END ---


def combine_scenario_files(
    scenario_files: List[str],
    output_file: str,
    output_file_ext: Optional[str] = None,
    verbose: bool = True,
) -> Optional[str]:
    """
    Combine multiple scenario parquet files into a single regional table.

    Args:
        scenario_files: List of paths to scenario parquet files from A_5a
        output_file: Path to output consolidated parquet file
        output_file_ext: Optional path to external copy (e.g., ATLAS-Trade repo)
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    output_file = Path(output_file)

    # Required columns from each scenario file -- carries A_5a's full output through
    # (technology-level absolute production alongside the derived shares), not just
    # the share/total subset previously kept.
    required_cols = [
        "Region",
        "Year",
        "Total_Steel",
        "BF_BOF",
        "BF_BOF_CCS",
        "DRI_H2_EAF",
        "DRI_NG_EAF",
        "DRI_NG_EAF_CCS",
        "SCRAP_EAF",
        "Total_DRI_Steel",
        "Total_BF_BOF_Steel",
        "DRI_Share",
        "SCRAP_Share",
        "BF_BOF_Share",
    ]

    try:
        frames = []
        for scenario_file in scenario_files:
            scenario_path = Path(scenario_file)
            if not scenario_path.exists():
                if verbose:
                    print(f"    Warning: Scenario file not found: {scenario_path}")
                continue

            if verbose:
                print(f"    Loading: {scenario_path.name}")

            df = pd.read_parquet(scenario_path)

            # Check for required columns
            missing = [c for c in required_cols if c not in df.columns]
            if missing:
                if verbose:
                    print(f"    Error: Missing columns in {scenario_path.name}: {missing}")
                continue

            # Extract scenario name from filename
            # Expected format: A_5a_steel_data_{scenario}.parquet
            scenario_name = scenario_path.stem.replace("A_5a_steel_data_", "")

            # Select and rename columns
            out_df = df[required_cols].copy()
            out_df["scenario"] = scenario_name
            out_df = out_df.rename(
                columns={
                    "Region": "remind_region",
                    "Total_Steel": "raw_steel_demand_mt",
                }
            )

            # Ensure numeric types (everything except the region/scenario labels)
            numeric_cols = [c for c in out_df.columns if c not in ("remind_region", "scenario")]
            for col in numeric_cols:
                out_df[col] = pd.to_numeric(out_df[col], errors="coerce")

            # Calculate combined share
            out_df["DRI_plus_BF_BOF_Share"] = out_df["DRI_Share"] + out_df["BF_BOF_Share"]

            # Steel demand excluding the (green) DRI routes: Total minus DRI-H2/DRI-NG/DRI-NG-CCS
            # (= BF_BOF + BF_BOF_CCS + SCRAP_EAF). This is the scope of the Steel-iq "combined"
            # (fossil_unabated + scrap_eaf) supply curve, and the series A_5d caps against
            # historical income-group CAGR bounds. Uncapped here. clip(lower=0) only guards
            # float noise where DRI ~= Total.
            dri_leaves = (
                out_df[["DRI_H2_EAF", "DRI_NG_EAF", "DRI_NG_EAF_CCS"]].fillna(0).sum(axis=1)
            )
            out_df["non_dri_steel_demand_mt"] = (out_df["raw_steel_demand_mt"] - dri_leaves).clip(
                lower=0
            )

            frames.append(out_df)

            if verbose:
                print(f"    Loaded {len(out_df):,} rows from {scenario_name}")

        if not frames:
            if verbose:
                print("    Error: No valid scenario files loaded")
            return None

        # Combine all scenarios
        if verbose:
            print(f"    Combining {len(frames)} scenario files...")

        combined = pd.concat(frames, ignore_index=True)

        # Select final columns in order
        final_cols = [
            "scenario",
            "Year",
            "remind_region",
            "raw_steel_demand_mt",
            "BF_BOF",
            "BF_BOF_CCS",
            "DRI_H2_EAF",
            "DRI_NG_EAF",
            "DRI_NG_EAF_CCS",
            "SCRAP_EAF",
            "Total_DRI_Steel",
            "Total_BF_BOF_Steel",
            "DRI_Share",
            "SCRAP_Share",
            "BF_BOF_Share",
            "DRI_plus_BF_BOF_Share",
            "non_dri_steel_demand_mt",
        ]

        combined = combined[final_cols]

        # Sort by Year, scenario, region
        combined = combined.sort_values(["Year", "scenario", "remind_region"]).reset_index(
            drop=True
        )

        if verbose:
            print(f"    Combined table: {len(combined):,} rows")

        # Save main output
        output_file.parent.mkdir(parents=True, exist_ok=True)
        combined.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {output_file.stat().st_size / 1024**2:.1f} MB")

        # Save external copy if specified
        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            combined.to_parquet(
                output_file_ext, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved external copy: {output_file_ext}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error during combination: {e}")
            import traceback

            traceback.print_exc()
        return None


def expand_to_atlas_regions(
    remind_file: str,
    atlas_to_remind_map: Dict[str, str],
    output_file: str,
    output_file_ext: Optional[str] = None,
    verbose: bool = True,
) -> Optional[str]:
    """
    Build a mirrored ATLAS-region output by broadcasting each REMIND region's
    row to its child ATLAS regions, per a pragmatic hardcoded mapping
    (config.yaml: atlas_region_mirror.mapping).

    raw_steel_demand_mt is dropped in the ATLAS output since broadcasting an
    absolute quantity to multiple ATLAS regions would overstate totals when
    summed (e.g. SSA's demand would appear 3x under EAF+WSA+SAF).

    Args:
        remind_file: Path to the A_5b REMIND-level parquet output
        atlas_to_remind_map: Dict mapping ATLAS region code -> REMIND region code
        output_file: Path to output ATLAS-mirrored parquet file
        output_file_ext: Optional path to external copy (e.g., ATLAS-Trade repo)
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    remind_file = Path(remind_file)
    output_file = Path(output_file)

    try:
        if not remind_file.exists():
            if verbose:
                print(f"    Error: REMIND file not found: {remind_file}")
            return None

        if verbose:
            print(f"    Loading: {remind_file.name}")

        df = pd.read_parquet(remind_file)

        expanded = utils.expand_regions_via_mapping(
            df, atlas_to_remind_map, coarse_col="remind_region", fine_col="atlas_region"
        )
        expanded = expanded.drop(columns=["raw_steel_demand_mt"], errors="ignore")

        final_cols = [
            "scenario",
            "Year",
            "atlas_region",
            "remind_region",
            "DRI_Share",
            "SCRAP_Share",
            "BF_BOF_Share",
            "DRI_plus_BF_BOF_Share",
        ]
        final_cols = [c for c in final_cols if c in expanded.columns]
        expanded = expanded[final_cols]
        expanded = expanded.sort_values(["Year", "scenario", "atlas_region"]).reset_index(drop=True)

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

    parser = argparse.ArgumentParser(description="Combine REMIND scenario files")
    parser.add_argument(
        "--output-file", type=str, required=True, help="Path to output consolidated parquet file"
    )
    parser.add_argument(
        "--output-file-ext", type=str, default=None, help="Path to external copy (optional)"
    )
    parser.add_argument(
        "--scenario-files",
        nargs="+",
        required=True,
        help="List of scenario parquet files to combine",
    )
    args = parser.parse_args()

    combine_scenario_files(
        scenario_files=args.scenario_files,
        output_file=args.output_file,
        output_file_ext=args.output_file_ext,
        verbose=True,
    )
