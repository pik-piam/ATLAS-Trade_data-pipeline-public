#!/usr/bin/env python3
"""Run A_2: BACI Filtering step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_2_BACI_filtering import filter_baci_data_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 7:
        print(
            "Usage: python run_a2_baci_filtering_by_year_hs.py <baci_input> <region_map> <output> "
            "<year> <hs_chapter> <region_col>"
        )
        sys.exit(1)

    baci_input = sys.argv[1]
    region_map = sys.argv[2]
    output = sys.argv[3]
    year = int(sys.argv[4])
    hs_chapter = int(sys.argv[5])
    region_col = sys.argv[6]

    filter_baci_data_by_year_hs(baci_input, region_map, output, year, hs_chapter, region_col)
