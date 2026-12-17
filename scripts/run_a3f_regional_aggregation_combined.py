#!/usr/bin/env python3
"""Run A_3f: Regional Aggregation step - combines all year/HS chapters for a specific region type."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3f_regional_aggregation import aggregate_all_years_hs_to_regional

if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(
            "Usage: python run_a3f_regional_aggregation_combined.py <output_regional> "
            "<output_regional_ext> <region_type>"
        )
        print("  region_type: Region type identifier (e.g., 'REMIND' or 'ATLAS')")
        sys.exit(1)

    output_regional = sys.argv[1]
    output_regional_ext = sys.argv[2]
    region_type = sys.argv[3]
    aggregate_all_years_hs_to_regional(
        output_regional, output_regional_ext, region_type=region_type
    )
