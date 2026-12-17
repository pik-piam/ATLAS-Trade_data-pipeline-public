"""
Script: run_a5a_remind_shares.py (A_5a - REMIND shares processing)

Purpose:
    Process individual REMIND MIF scenario files to extract steel production shares.

    Step A_5a: Process each scenario MIF file -> parquet files (parallel by scenario)

Usage:
    pixi run python scripts/run_a5a_remind_shares.py <mif_file> <output_file> <scenario>

Arguments:
    mif_file: Path to input REMIND MIF CSV file
    output_file: Path to output parquet file
    scenario: Scenario name (e.g., NPi2025)

Output:
    Parquet file with steel production data and shares
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5a_REMIND_shares_processing import process_remind_scenario

# --- PATH SETUP END ---


def main():
    """Entry point for A_5a rule."""
    if len(sys.argv) != 4:
        print("Usage: python run_a5a_remind_shares.py <mif_file> <output_file> <scenario>")
        print("  mif_file: Path to input REMIND MIF CSV file")
        print("  output_file: Path to output parquet file")
        print("  scenario: Scenario name (e.g., NPi2025)")
        sys.exit(1)

    mif_file = sys.argv[1]
    output_file = sys.argv[2]
    scenario = sys.argv[3]

    result = process_remind_scenario(
        mif_file=mif_file, scenario=scenario, output_file=output_file, verbose=True
    )

    if result:
        print(f"\n>>> SUCCESS: Processed scenario {scenario}")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print(f"\n>>> FAILED: Could not process scenario {scenario}")
        sys.exit(1)


if __name__ == "__main__":
    main()
