"""
Script: run_a7_cbam.py (A_7 - CBAM CO2 intensity and REMIND shares merging)

Purpose:
    Merge CBAM CO2 intensity data with REMIND share data to create a
    comprehensive tidy dataset with CO2 intensities, shares, and weighted averages.

    Step A_7: Merge CBAM CSV + REMIND parquet -> merged parquet

Usage:
    pixi run python scripts/run_a7_cbam.py <cbam_file> <remind_file> <output_file> <output_file_ext>

Arguments:
    cbam_file: Path to CBAM CO2 intensity CSV file
    remind_file: Path to REMIND share data parquet file (from A_5b)
    output_file: Path to output merged parquet file
    output_file_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/...)

Output:
    Parquet file with tidy format containing:
    - REGION, Year, Scenario
    - CO2 intensity columns (SCRAP-EAF, DRI-EAF, BF-BOF, default)
    - Share columns (DRI_Share, SCRAP_Share, BF_BOF_Share)
    - Derived columns (SCRAP_BOF_Share, SCRAP_new_Share, BF_BOF_new_Share)
    - Weighted_CO2_intensity

    Plus optional external copy at output_file_ext
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_7_CBAM_processing import process_cbam_merge

# --- PATH SETUP END ---


def main():
    """Entry point for A_7 rule."""
    if len(sys.argv) < 4 or len(sys.argv) > 5:
        print(
            "Usage: python run_a7_cbam.py <cbam_file> <remind_file> <output_file> [<output_file_ext>]"
        )
        print("  cbam_file: Path to CBAM CO2 intensity CSV file")
        print("  remind_file: Path to REMIND share data parquet file (from A_5b)")
        print("  output_file: Path to output merged parquet file")
        print("  output_file_ext: Optional path to external copy")
        sys.exit(1)

    cbam_file = sys.argv[1]
    remind_file = sys.argv[2]
    output_file = sys.argv[3]
    output_file_ext = sys.argv[4] if len(sys.argv) > 4 else None

    result = process_cbam_merge(
        cbam_file=cbam_file,
        remind_file=remind_file,
        output_file=output_file,
        output_file_ext=output_file_ext,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Merged CBAM and REMIND data")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not merge CBAM and REMIND data")
        sys.exit(1)


if __name__ == "__main__":
    main()
