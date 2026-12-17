"""
Script: run_a6_mfa_fabrication.py (A_6 - MFA fabrication processing)

Purpose:
    Process MFA fabrication market data and convert units from t to Mt.

    Step A_6: Process fabrication CSV -> parquet file with regional mappings

Usage:
    pixi run python scripts/run_a6_mfa_fabrication.py <input_file> <region_map> <output_local> \
        <output_external> <region_col> <region_resolution>

Arguments:
    input_file: Path to input fabrication CSV file
    region_map: Path to region mapping CSV file
    output_local: Path to local output parquet file
    output_external: Path to external output parquet file (ATLAS-Trade)
    region_col: Region column to use for mapping (default "RegionCode")
    region_resolution: Region resolution of the MFA data, "iso3" or "H12" (with "H12",
        region_map is only used to check that the regions are REMIND regions)

Output:
    Parquet file with fabrication data in Mt units with regional mappings
"""

import sys
import shutil
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_6_MFA_fabrication_processing import process_fabrication_data

# --- PATH SETUP END ---


def main():
    """Entry point for A_6 rule."""
    if len(sys.argv) != 7:
        print(
            "Usage: python run_a6_mfa_fabrication.py <input_file> <region_map> <output_local> "
            "<output_external> <region_col> <region_resolution>"
        )
        print("  input_file: Path to input fabrication CSV file")
        print("  region_map: Path to region mapping CSV file")
        print("  output_local: Path to local output parquet file")
        print("  output_external: Path to external output parquet file")
        print("  region_col: Region column to use for mapping")
        print("  region_resolution: Region resolution of the MFA data (iso3 or H12)")
        sys.exit(1)

    input_file = sys.argv[1]
    region_map = sys.argv[2]
    output_local = sys.argv[3]
    output_external = sys.argv[4]
    region_col = sys.argv[5]
    region_resolution = sys.argv[6]

    result = process_fabrication_data(
        input_file=input_file,
        region_map=region_map,
        output_file=output_local,
        region_col=region_col,
        region_resolution=region_resolution,
        verbose=True,
    )

    if result:
        # Copy to external location
        Path(output_external).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(output_local, output_external)
        print("\n>>> SUCCESS: Processed MFA fabrication data")
        print(f"    Output (local): {output_local}")
        print(f"    Output (external): {output_external}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not process MFA fabrication data")
        sys.exit(1)


if __name__ == "__main__":
    main()
