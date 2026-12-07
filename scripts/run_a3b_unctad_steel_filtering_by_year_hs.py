#!/usr/bin/env python3
"""Run A_3b: UNCTAD Steel Filtering step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3b_UNCTAD_filtering_steel import filter_unctad_steel_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a3b_unctad_steel_filtering_by_year_hs.py <input_csv> "
            "<output_parquet> <year> <hs_chapter>"
        )
        sys.exit(1)

    input_csv = sys.argv[1]
    output_parquet = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    filter_unctad_steel_by_year_hs(input_csv, output_parquet, year, hs_chapter)
