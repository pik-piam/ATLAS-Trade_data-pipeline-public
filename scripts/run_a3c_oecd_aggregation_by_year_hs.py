#!/usr/bin/env python3
"""Run A_3c_OECD: OECD transport costs aggregation step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3c_OECD_aggregation import aggregate_oecd_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a3c_oecd_aggregation_by_year_hs.py <input_parquet> <output_file> <year> <hs_chapter>"
        )
        print("  input_parquet: Path to A_3b_OECD filtered parquet file")
        print("  output_file: Path to output parquet file")
        print("  year: Year")
        print("  hs_chapter: HS chapter (26, 72, or 73)")
        sys.exit(1)

    input_parquet = sys.argv[1]
    output_file = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    aggregate_oecd_by_year_hs(input_parquet, output_file, year, hs_chapter)
