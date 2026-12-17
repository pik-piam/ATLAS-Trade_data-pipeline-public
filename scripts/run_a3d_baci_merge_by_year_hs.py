#!/usr/bin/env python3
"""
Run A_3d: BACI-UNCTAD-OECD Merge step by year and HS2 chapter.
Intelligently selects UNCTAD or OECD transport data (OECD preferred if available).
"""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3d__BACI_transport_merge_processing import (
    merge_bilateral_trade_with_transport_by_year_hs,
)

if __name__ == "__main__":
    if len(sys.argv) < 8:
        print(
            "Usage: python run_a3d_baci_merge_by_year_hs.py <baci_tariffs_file> "
            "<unctad_iso3_file> <unctad_regional_file> <oecd_iso3_file> <oecd_regional_file> "
            "<output_file> <year> <hs_chapter> [transport_year]"
        )
        print("  baci_tariffs_file: Path to BACI trade with tariffs parquet file")
        print("  unctad_iso3_file: Path to UNCTAD ISO3-level transport costs parquet file")
        print("  unctad_regional_file: Path to UNCTAD regional transport costs parquet file")
        print("  oecd_iso3_file: Path to OECD ISO3-level transport costs parquet file")
        print("  oecd_regional_file: Path to OECD regional transport costs parquet file")
        print("  output_file: Path to output parquet file")
        print("  year: BACI data year (e.g., 2023)")
        print("  hs_chapter: HS chapter (26, 72, or 73)")
        print(
            "  transport_year: Transport data year (optional, inferred from year if not provided)"
        )
        sys.exit(1)

    baci_tariffs_file = sys.argv[1]
    unctad_iso3_file = sys.argv[2]
    unctad_regional_file = sys.argv[3]
    oecd_iso3_file = sys.argv[4]
    oecd_regional_file = sys.argv[5]
    output_file = sys.argv[6]
    year = int(sys.argv[7])
    hs_chapter = int(sys.argv[8])
    transport_year = int(sys.argv[9]) if len(sys.argv) == 10 else None

    merge_bilateral_trade_with_transport_by_year_hs(
        baci_tariffs_file,
        unctad_iso3_file,
        unctad_regional_file,
        oecd_iso3_file,
        oecd_regional_file,
        output_file,
        year,
        hs_chapter,
        transport_year,
    )
