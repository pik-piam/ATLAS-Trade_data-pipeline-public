"""
Script: run_a5e_gem_capacity_regional.py (A_5e-3 - GEM capacity, regional level)

Purpose:
    Aggregate the ISO3-level GEM capacity stock to one region type and compute yearly and rolling
    5-year growth rates per technology.

Usage:
    pixi run python scripts/run_a5e_gem_capacity_regional.py <iso3_file> <output_levels> \
        <output_yearly> <output_rolling> <region_type>
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5e_GEM_steel_capacity import aggregate_gem_capacity_to_regional

# --- PATH SETUP END ---


def main():
    """Entry point for the A_5e regional rule."""
    if len(sys.argv) != 6:
        print(
            "Usage: python run_a5e_gem_capacity_regional.py <iso3_file> <output_levels> "
            "<output_yearly> <output_rolling> <region_type>"
        )
        sys.exit(1)

    iso3_file, output_levels, output_yearly, output_rolling, region_type = sys.argv[1:6]
    result = aggregate_gem_capacity_to_regional(
        iso3_file, output_levels, output_yearly, output_rolling, region_type, verbose=True
    )
    if result:
        print(f"\n>>> SUCCESS: Aggregated GEM capacity to {region_type} regions")
        sys.exit(0)
    print("\n>>> FAILED: Could not aggregate GEM capacity")
    sys.exit(1)


if __name__ == "__main__":
    main()
