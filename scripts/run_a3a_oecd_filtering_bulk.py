#!/usr/bin/env python3
"""Run A_3a_OECD: OECD ITIC Bulk Filtering by HS codes step."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3a_OECD_filtering_bulk import filter_oecd_bulk_by_hs_codes

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python run_a3a_oecd_filtering_bulk.py <oecd_bulk_file> <output_parquet>")
        print("  oecd_bulk_file: Path to OECD_ITIC2026_bulkfile.csv")
        print("  output_parquet: Path to output parquet file")
        sys.exit(1)

    oecd_bulk_file = sys.argv[1]
    output_parquet = sys.argv[2]

    filter_oecd_bulk_by_hs_codes(oecd_bulk_file, output_parquet)
