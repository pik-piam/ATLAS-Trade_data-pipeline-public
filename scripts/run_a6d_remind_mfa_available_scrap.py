"""
Script: run_a6d_remind_mfa_available_scrap.py (A_6d - REMIND-MFA available scrap)

Purpose:
    Take the REMIND-MFA scrap used in scrap-based steel production per ISO3 and
    year, convert t -> Mt, and aggregate to the REMIND and ATLAS regions. Excess
    scrap and the end-of-life flows are carried along as comparison columns.
    With --region-resolution H12 the inputs are already at REMIND region resolution
    and only the REMIND table is written.

Usage:
    pixi run python scripts/run_a6d_remind_mfa_available_scrap.py <production_file> \
        <excess_file> <eol_pre_trade_file> <eol_post_trade_file> <region_map> \
        [--region-resolution {iso3,H12}] [--output-iso3 PATH] [--output-remind PATH] \
        [--output-atlas PATH] [--output-remind-ext PATH] [--output-atlas-ext PATH]

Output:
    ISO3-level, REMIND-level and ATLAS-level parquet files (Mt), as requested; the
    REMIND and ATLAS tables optionally also copied to the external paths (ATLAS-Trade repo)
"""

import argparse
import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_6d_REMIND_MFA_available_scrap import process_available_scrap

# --- PATH SETUP END ---


def main():
    """Entry point for A_6d rule."""
    parser = argparse.ArgumentParser(description="A_6d REMIND-MFA available scrap")
    parser.add_argument("production_file")
    parser.add_argument("excess_file")
    parser.add_argument("eol_pre_trade_file")
    parser.add_argument("eol_post_trade_file")
    parser.add_argument("region_map")
    parser.add_argument("--region-resolution", choices=["iso3", "H12"], default="iso3")
    parser.add_argument("--output-iso3")
    parser.add_argument("--output-remind")
    parser.add_argument("--output-atlas")
    parser.add_argument("--output-remind-ext")
    parser.add_argument("--output-atlas-ext")
    args = parser.parse_args()

    output_regional = {
        region_type: path
        for region_type, path in (("REMIND", args.output_remind), ("ATLAS", args.output_atlas))
        if path
    }
    output_regional_ext = {
        region_type: path
        for region_type, path in (
            ("REMIND", args.output_remind_ext),
            ("ATLAS", args.output_atlas_ext),
        )
        if path
    }
    if not output_regional and not args.output_iso3:
        parser.error("no output given")

    result = process_available_scrap(
        input_files={
            "steel_production_scrap_based": args.production_file,
            "excess_scrap": args.excess_file,
            "eol_scrap_pre_trade": args.eol_pre_trade_file,
            "eol_scrap_post_trade": args.eol_post_trade_file,
        },
        region_map=args.region_map,
        output_iso3=args.output_iso3,
        output_regional=output_regional,
        output_regional_ext=output_regional_ext or None,
        region_resolution=args.region_resolution,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Processed REMIND-MFA available scrap")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not process REMIND-MFA available scrap")
        sys.exit(1)


if __name__ == "__main__":
    main()
