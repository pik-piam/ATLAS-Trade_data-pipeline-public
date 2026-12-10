"""
Script: run_a6b_mfa_fabrication_regional_aggregation.py (A_6b - Regional aggregation)

Purpose:
    Aggregate ISO3-level MFA fabrication data to regional level for a specific region type.
    Second step of the two-step A_6 workflow.

    Step A_6: Process fabrication CSV -> ISO3-level parquet with regional mappings
    Step A_6b: Aggregate ISO3 data -> Regional parquet per region type

Usage:
    pixi run python scripts/run_a6b_mfa_fabrication_regional_aggregation.py <iso3_file> \
        <output_regional> <output_regional_ext> <region_type>

Arguments:
    iso3_file: Path to ISO3-level MFA parquet file (output from A_6)
    output_regional: Path to output regional-level parquet file
    output_regional_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/...)
    region_type: Region type to aggregate by (REMIND or ATLAS)

Output:
    Parquet file at output_regional with columns: [Time, region, value_mt]
    where 'region' is the aggregated region column based on region_type
    Plus optional external copy at output_regional_ext
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_6b_MFA_fabrication_regional_aggregation import aggregate_mfa_to_regional

# --- PATH SETUP END ---


def main():
    """Entry point for A_6b rule."""
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a6b_mfa_fabrication_regional_aggregation.py <iso3_file> "
            "<output_regional> <output_regional_ext> <region_type>"
        )
        print("  iso3_file: ISO3-level MFA parquet file (from A_6)")
        print("  output_regional: Output path for regional parquet")
        print("  output_regional_ext: External copy path (e.g., for ATLAS-Trade repo)")
        print("  region_type: Region type to aggregate by (REMIND or ATLAS)")
        sys.exit(1)

    iso3_file = sys.argv[1]
    output_regional = sys.argv[2]
    output_regional_ext = sys.argv[3]
    region_type = sys.argv[4]

    result = aggregate_mfa_to_regional(
        iso3_file=iso3_file,
        output_regional=output_regional,
        output_regional_ext=output_regional_ext,
        region_type=region_type,
        verbose=True,
    )

    if result:
        print(f"\n>>> SUCCESS: Aggregated MFA fabrication data to {region_type} regions")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print(f"\n>>> FAILED: Regional aggregation failed for {region_type}")
        sys.exit(1)


if __name__ == "__main__":
    main()
