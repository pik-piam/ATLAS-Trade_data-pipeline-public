"""
Script: run_a4_worldsteel_iso3_by_category.py (A_4a - ISO3-level processing)

Purpose:
    Process a single WorldSteel product category Excel file.
    Part of the two-step A_4 workflow for parallel category processing.

    Step A_4a: Process each category -> ISO3-level parquet files (parallel)
    Step A_4b: Aggregate all categories -> Regional parquet (single step)

Usage:
    pixi run python scripts/run_a4_worldsteel_iso3_by_category.py <excel_file> <region_map> \
        <output_iso3> <category> <start_year>

Arguments:
    excel_file: Path to input Excel file (e.g., data/raw_data/World_Steel/P02_ingots_2023-10-23.xlsx)
    region_map: Path to region mapping CSV file
    output_iso3: Path to output ISO3-level parquet file
    category: Product category name (e.g., P02_ingots)
    start_year: Minimum year to include from Excel file (from config.yaml)

Output:
    Parquet file at output_iso3 with columns: [Year, country, iso3, RegionCode, ATLAS_CODE, category, quantity]
    Note: Additional region columns (e.g., ATLAS_CODE) are determined by config.yaml's additional_region_columns
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_4_WorldSteel_Steel_Production_data_processing import (
    process_worldsteel_iso3_by_category,
)

# --- PATH SETUP END ---


def main():
    """Entry point for A_4a rule."""
    if len(sys.argv) != 6:
        print(
            "Usage: python run_a4_worldsteel_iso3_by_category.py <excel_file> <region_map> "
            "<output_iso3> <category> <start_year>"
        )
        sys.exit(1)

    excel_file = sys.argv[1]
    region_map = sys.argv[2]
    output_iso3 = sys.argv[3]
    category = sys.argv[4]
    start_year = int(sys.argv[5])

    result = process_worldsteel_iso3_by_category(
        excel_file=excel_file,
        region_map_file=region_map,
        output_iso3=output_iso3,
        category=category,
        start_year=start_year,
        verbose=True,
    )

    if result:
        print(f"\n>>> SUCCESS: Processed {category}")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print(f"\n>>> FAILED: Could not process {category}")
        sys.exit(1)


if __name__ == "__main__":
    main()
