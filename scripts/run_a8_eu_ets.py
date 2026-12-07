"""
Script: run_a8_eu_ets.py (A_8 - EU ETS Price Projections and CBAM Factor Processing)

Purpose:
    Process EU ETS price projections and CBAM factor data from Excel to parquet.

    Step A_8: Process EU-ETS-price_projections.xlsx + free-allocations-cbam-factor.xlsx -> parquet file

Usage:
    pixi run python scripts/run_a8_eu_ets.py <ets_file> <region_map_file> <cbam_factor_file> <output_file>

Arguments:
    ets_file: Path to EU ETS price projections Excel file
    region_map_file: Path to REMIND region mapping CSV file
    cbam_factor_file: Path to free-allocations-cbam-factor.xlsx
    output_file: Path to output parquet file

Output:
    Parquet file with EU ETS price projections and CBAM factor data containing:
    - Region (REMIND region codes)
    - year (2023-2050)
    - Bound (LOW, MID, HIGH, MAX, MIN, FUTURE)
    - CO2_price (averaged for duplicate region/year/bound combinations)
    - cbam_factor (same value for all bounds, from the CBAM factor file)

    All REMIND regions are included, even if no data exists for them (empty cells).
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_8_EU_ETS_processing import process_ets_data

# --- PATH SETUP END ---


def main():
    """Entry point for A_8 rule."""
    if len(sys.argv) < 5 or len(sys.argv) > 6:
        print(
            "Usage: python run_a8_eu_ets.py <ets_file> <region_map_file> <cbam_factor_file> "
            "<output_file> [<output_file_ext>]"
        )
        print("  ets_file: Path to EU ETS price projections Excel file")
        print("  region_map_file: Path to REMIND region mapping CSV file")
        print("  cbam_factor_file: Path to free-allocations-cbam-factor.xlsx")
        print("  output_file: Path to output parquet file")
        print("  output_file_ext: Optional path to external copy")
        sys.exit(1)

    ets_file = sys.argv[1]
    region_map_file = sys.argv[2]
    cbam_factor_file = sys.argv[3]
    output_file = sys.argv[4]
    output_file_ext = sys.argv[5] if len(sys.argv) > 5 else None

    result = process_ets_data(
        input_file=ets_file,
        region_mapping_file=region_map_file,
        cbam_factor_file=cbam_factor_file,
        output_file=output_file,
        output_file_ext=output_file_ext,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Processed EU ETS price projections and CBAM factor data")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not process EU ETS and CBAM factor data")
        sys.exit(1)


if __name__ == "__main__":
    main()
