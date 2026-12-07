"""
Script: run_a5e_gem_units.py (A_5e-1 - GEM steel-making unit table)

Purpose:
    Build the unit-level capacity table (capacity, start year, removal year) from the raw GEM
    Global Iron and Steel Tracker workbooks, plus a log of dropped / fallback / undated units.

Usage:
    pixi run python scripts/run_a5e_gem_units.py <steel_unit_file> <plant_file> \
        <output_units> <output_log>
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5e_GEM_steel_capacity import process_gem_units

# --- PATH SETUP END ---


def main():
    """Entry point for the A_5e unit-table rule."""
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a5e_gem_units.py <steel_unit_file> <plant_file> "
            "<output_units> <output_log>"
        )
        sys.exit(1)

    steel_unit_file, plant_file, output_units, output_log = sys.argv[1:5]
    result = process_gem_units(steel_unit_file, plant_file, output_units, output_log, verbose=True)
    if result:
        print("\n>>> SUCCESS: Built GEM steel-making unit table")
        sys.exit(0)
    print("\n>>> FAILED: Could not build GEM steel-making unit table")
    sys.exit(1)


if __name__ == "__main__":
    main()
