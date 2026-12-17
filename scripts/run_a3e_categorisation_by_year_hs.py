#!/usr/bin/env python3
"""Run A_3e: Categorisation step by year and HS2 chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3e_categorisation import categorise_by_year_hs

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a3e_categorisation_by_year_hs.py <input_file> <output_file> <year> <hs_chapter>"
        )
        sys.exit(1)

    input_file = sys.argv[1]
    output_file = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    categorise_by_year_hs(input_file, output_file, year, hs_chapter)
