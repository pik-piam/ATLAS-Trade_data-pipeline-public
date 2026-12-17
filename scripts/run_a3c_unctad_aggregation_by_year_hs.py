#!/usr/bin/env python3
"""Run A_3c: UNCTAD Regional Aggregation step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3c_UNCTAD_aggregation import aggregate_unctad_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a3c_unctad_aggregation_by_year_hs.py <input_parquet> "
            "<output_parquet> <year> <hs_chapter>"
        )
        sys.exit(1)

    input_parquet = sys.argv[1]
    output_parquet = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    aggregate_unctad_by_year_hs(input_parquet, output_parquet, year, hs_chapter)
