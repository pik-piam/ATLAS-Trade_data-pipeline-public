"""
Script: run_a5e_gem_capacity_iso3.py (A_5e-2 - GEM capacity stock, ISO3 level)

Purpose:
    Turn the GEM unit table into a year-end capacity stock per country and technology
    (BOF, EAF_IF, combined) and attach REMIND / ATLAS region codes.

Usage:
    pixi run python scripts/run_a5e_gem_capacity_iso3.py <units_file> <region_map> <output_iso3>
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5e_GEM_steel_capacity import process_gem_capacity_iso3

# --- PATH SETUP END ---


def main():
    """Entry point for the A_5e ISO3 rule."""
    if len(sys.argv) != 4:
        print("Usage: python run_a5e_gem_capacity_iso3.py <units_file> <region_map> <output_iso3>")
        sys.exit(1)

    units_file, region_map, output_iso3 = sys.argv[1:4]
    result = process_gem_capacity_iso3(units_file, region_map, output_iso3, verbose=True)
    if result:
        print("\n>>> SUCCESS: Built GEM capacity stock (ISO3)")
        sys.exit(0)
    print("\n>>> FAILED: Could not build GEM capacity stock")
    sys.exit(1)


if __name__ == "__main__":
    main()
