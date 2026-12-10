"""
Script: run_a5b_atlas_regional_aggregation.py
(A_5b ATLAS regional aggregation via MFA demand-share downscaling)

Purpose:
    Build the ATLAS-region production/technology-share table (mirroring
    A_5b REMIND's full schema) by downscaling REMIND regional production
    with ISO3-level MFA fabrication-demand shares (A_6) as weights,
    computed per ISO3 country against its true REMIND region.

Usage:
    pixi run python scripts/run_a5b_atlas_regional_aggregation.py \
        <remind_file> <mfa_file> <output_file> <output_file_ext> <output_iso3_file>

Arguments:
    remind_file: Path to the A_5b REMIND regional parquet
    mfa_file: Path to the A_6 ISO3-level MFA parquet
    output_file: Path to output ATLAS-region parquet
    output_file_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/)
    output_iso3_file: Path to the ISO3-level intermediate parquet (not mirrored externally)
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5b_ATLAS_regional_aggregation import aggregate_atlas_production

# --- PATH SETUP END ---


def main():
    """Entry point for A_5b ATLAS regional aggregation rule."""
    if len(sys.argv) != 6:
        print(
            "Usage: python run_a5b_atlas_regional_aggregation.py <remind_file> "
            "<mfa_file> <output_file> <output_file_ext> <output_iso3_file>"
        )
        print("  remind_file: Path to the A_5b REMIND regional parquet")
        print("  mfa_file: Path to the A_6 ISO3-level MFA parquet")
        print("  output_file: Path to output ATLAS-region parquet")
        print("  output_file_ext: Path to external copy")
        print("  output_iso3_file: Path to the ISO3-level intermediate parquet")
        sys.exit(1)

    remind_file = sys.argv[1]
    mfa_file = sys.argv[2]
    output_file = sys.argv[3]
    output_file_ext = sys.argv[4]
    output_iso3_file = sys.argv[5]

    result = aggregate_atlas_production(
        remind_file=remind_file,
        mfa_file=mfa_file,
        output_file=output_file,
        output_file_ext=output_file_ext,
        output_iso3_file=output_iso3_file,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Built ATLAS-region regional aggregation")
        print(f"    Output: {result}")
        if output_file_ext:
            print(f"    External copy: {output_file_ext}")
        if output_iso3_file:
            print(f"    ISO3 intermediate: {output_iso3_file}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not build ATLAS-region regional aggregation")
        sys.exit(1)


if __name__ == "__main__":
    main()
