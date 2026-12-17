"""
Script: run_a5f_oecd_capacity_iso3.py (A_5f - OECD steelmaking capacity, ISO3 level)

Usage:
    pixi run python scripts/run_a5f_oecd_capacity_iso3.py <oecd_csv> <region_map> <output_iso3>
"""

import argparse
import sys
from pathlib import Path

current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5f_OECD_steel_capacity import process_oecd_capacity_iso3  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="A_5f: OECD steelmaking capacity -> ISO3 parquet")
    parser.add_argument("oecd_file")
    parser.add_argument("region_map_file")
    parser.add_argument("output_iso3")
    args = parser.parse_args()
    ok = process_oecd_capacity_iso3(args.oecd_file, args.region_map_file, args.output_iso3)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
