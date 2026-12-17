"""
Script: run_a4_worldsteel_regional_aggregation.py (A_4b - Regional aggregation)

Purpose:
    Combine all ISO3-level category parquet files from A_4a and aggregate to regional level.
    Second step of the two-step A_4 workflow.

    Step A_4a: Process each category -> ISO3-level parquet files (parallel)
    Step A_4b: Aggregate all categories -> Regional parquet per region type

Usage:
    pixi run python scripts/run_a4_worldsteel_regional_aggregation.py <output_regional> \
        <output_regional_ext> <iso3_file_1> [<iso3_file_2> ...] <region_type>

Arguments:
    output_regional: Path to output regional-level parquet file
    output_regional_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/...)
    <iso3_file_N>: Paths to all ISO3-level parquet files from A_4a (space-separated)
    region_type: Region type to aggregate by (REMIND or ATLAS)

Output:
    Parquet file at output_regional with columns: [Year, region, category, quantity]
    where 'region' is RegionCode for REMIND or ATLAS_CODE for ATLAS
    Plus optional external copy at output_regional_ext
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_4_WorldSteel_Steel_Production_data_processing import (
    aggregate_worldsteel_to_regional,
)

# --- PATH SETUP END ---


def main():
    """Entry point for A_4b rule."""
    if len(sys.argv) < 5:
        print(
            "Usage: python run_a4_worldsteel_regional_aggregation.py <output_regional> "
            "<output_regional_ext> <iso3_file_1> [<iso3_file_2> ...] <region_type>"
        )
        print("  output_regional: Output path for regional parquet")
        print("  output_regional_ext: External copy path (e.g., for ATLAS-Trade repo)")
        print("  <iso3_file_N>: ISO3-level parquet files to aggregate (one or more)")
        print("  region_type: Region type to aggregate by (REMIND or ATLAS)")
        sys.exit(1)

    output_regional = sys.argv[1]
    output_regional_ext = sys.argv[2]
    region_type = sys.argv[-1]  # Last argument is region_type
    iso3_files = sys.argv[3:-1]  # All arguments between output paths and region_type

    result = aggregate_worldsteel_to_regional(
        iso3_parquets=iso3_files,
        output_regional=output_regional,
        output_regional_ext=output_regional_ext,
        region_type=region_type,
        verbose=True,
    )

    if result:
        print(f"\n>>> SUCCESS: Aggregated {len(iso3_files)} ISO3 files to regional level")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Regional aggregation failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
