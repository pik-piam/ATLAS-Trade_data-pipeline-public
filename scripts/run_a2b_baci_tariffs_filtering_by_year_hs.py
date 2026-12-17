#!/usr/bin/env python3
"""Run A_2b: BACI tariff filtering step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_2b_BACI_tariffs_filtering_mapping import filter_tariff_data_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 7:
        print(
            "Usage: python run_a2b_baci_tariffs_filtering_by_year_hs.py <tariff_input> "
            "<region_map> <output> <year> <hs_chapter> <region_col>"
        )
        sys.exit(1)

    tariff_input = sys.argv[1]
    region_map = sys.argv[2]
    output = sys.argv[3]
    year = int(sys.argv[4])
    hs_chapter = int(sys.argv[5])
    region_col = sys.argv[6]

    filter_tariff_data_by_year_hs(tariff_input, region_map, output, year, hs_chapter, region_col)
