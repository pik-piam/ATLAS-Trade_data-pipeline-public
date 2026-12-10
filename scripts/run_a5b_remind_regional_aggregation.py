"""
Script: run_a5b_remind_regional_aggregation.py (A_5b - REMIND regional aggregation)

Purpose:
    Combine all REMIND scenario parquet files from A_5a into a single
    consolidated regional table for model inputs.

    Step A_5b: Combine scenario files -> consolidated parquet (single step)

Usage:
    pixi run python scripts/run_a5b_remind_regional_aggregation.py <output_file> \
        <output_file_ext> <scenario_file_1> [<scenario_file_2> ...]

Arguments:
    output_file: Path to output consolidated parquet file
    output_file_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/)
    <scenario_file_N>: Paths to scenario parquet files from A_5a (space-separated)

Output:
    Consolidated parquet file with all scenarios combined
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5b_REMIND_regional_aggregation import combine_scenario_files

# --- PATH SETUP END ---


def main():
    """Entry point for A_5b rule."""
    if len(sys.argv) < 4:
        print(
            "Usage: python run_a5b_remind_regional_aggregation.py <output_file> "
            "<output_file_ext> <scenario_file_1> [<scenario_file_2> ...]"
        )
        print("  output_file: Path to output consolidated parquet file")
        print("  output_file_ext: Path to external copy")
        print("  <scenario_file_N>: Scenario parquet files to combine")
        sys.exit(1)

    output_file = sys.argv[1]
    output_file_ext = sys.argv[2]
    scenario_files = sys.argv[3:]  # All remaining arguments are scenario files

    result = combine_scenario_files(
        scenario_files=scenario_files,
        output_file=output_file,
        output_file_ext=output_file_ext,
        verbose=True,
    )

    if result:
        print(f"\n>>> SUCCESS: Combined {len(scenario_files)} scenario files")
        print(f"    Output: {result}")
        if output_file_ext:
            print(f"    External copy: {output_file_ext}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not combine scenario files")
        sys.exit(1)


if __name__ == "__main__":
    main()
