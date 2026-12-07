#!/usr/bin/env python3
"""Run A_2 (bulk): BACI trade bulk-filtering step by year, all configured HS chapters."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_2_BACI_filtering_bulk import filter_baci_bulk_by_year

if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: python run_a2_baci_filtering_bulk.py <baci_input> <output> <year>")
        sys.exit(1)

    baci_input = sys.argv[1]
    output = sys.argv[2]
    year = int(sys.argv[3])

    filter_baci_bulk_by_year(baci_input, output, year)
