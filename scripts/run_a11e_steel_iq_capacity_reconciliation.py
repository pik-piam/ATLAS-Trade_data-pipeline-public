"""
Script: run_a11e_steel_iq_capacity_reconciliation.py (A_11e - country capacity reconciliation)

Purpose:
    Per-country reconciliation of the Steel-iq plant capacity (A_11a combined ladder) against
    WorldSteel production, OECD and GEM capacity; writes the per-country plant factors A_11d
    applies, and a per-region summary.

Usage:
    pixi run python scripts/run_a11e_steel_iq_capacity_reconciliation.py <a11a_combined_csv>
        <a4_iso3_crude> <oecd_iso3> <gem_iso3> <gem_units> <countries_out> <regions_out>
        --region-type {ATLAS,REMIND}
"""

import argparse
import sys
from pathlib import Path

current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_11e_steel_iq_capacity_reconciliation import (  # noqa: E402
    process_capacity_reconciliation,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    for name in (
        "plants_csv",
        "worldsteel_iso3",
        "oecd_iso3",
        "gem_iso3",
        "gem_units",
        "countries_output",
        "regions_output",
    ):
        parser.add_argument(name, type=Path)
    parser.add_argument("--region-type", required=True, choices=["ATLAS", "REMIND"])
    args = parser.parse_args()
    process_capacity_reconciliation(**vars(args))


if __name__ == "__main__":
    main()
