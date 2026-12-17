#!/usr/bin/env python3
"""Run A_3h: export product-mix index per exporter region and year, for one region type."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3h_export_mix_index import run_export_mix_index

if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python run_a3h_export_mix_index.py <a3d2_input_dir> <output> "
            "<output_ext> <region_type>"
        )
        print("  region_type: Region type identifier (e.g., 'REMIND' or 'ATLAS')")
        sys.exit(1)

    input_dir, output, output_ext, region_type = sys.argv[1:5]
    run_export_mix_index(input_dir, output, output_ext, region_type=region_type)
