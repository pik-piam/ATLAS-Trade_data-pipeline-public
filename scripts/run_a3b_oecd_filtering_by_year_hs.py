#!/usr/bin/env python3
"""Run A_3b_OECD: OECD ITIC Steel Filtering step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3b_OECD_filtering_steel import filter_oecd_steel_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a3b_oecd_filtering_by_year_hs.py <oecd_bulk_file> <output_file> <year> <hs_chapter>"
        )
        print("  oecd_bulk_file: Path to OECD_ITIC2026_bulkfile.csv")
        print("  output_file: Path to output parquet file")
        print("  year: Year to filter for")
        print("  hs_chapter: HS chapter (26, 72, or 73)")
        sys.exit(1)

    oecd_bulk_file = sys.argv[1]
    output_file = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    filter_oecd_steel_by_year_hs(oecd_bulk_file, output_file, year, hs_chapter)
