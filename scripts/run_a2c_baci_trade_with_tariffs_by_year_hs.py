#!/usr/bin/env python3
"""Run A_2c: BACI-Tariffs merge step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_2c_BACI_trade_with_tariffs import merge_baci_with_tariffs_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 7:
        print(
            "Usage: python run_a2c_baci_trade_with_tariffs_by_year_hs.py <baci_input> "
            "<tariffs_input> <output> <year> <hs_chapter> <tariff_year>"
        )
        sys.exit(1)

    baci_input = sys.argv[1]
    tariffs_input = sys.argv[2]
    output = sys.argv[3]
    year = int(sys.argv[4])
    hs_chapter = int(sys.argv[5])
    tariff_year = int(sys.argv[6])

    merge_baci_with_tariffs_by_year_hs(
        baci_input, tariffs_input, output, year, hs_chapter, tariff_year
    )
