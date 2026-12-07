#!/usr/bin/env python3
"""Run the A_3e1 residual-outlier side-report scan for a specific HS chapter."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3e1_residual_outlier_scan import scan_residual_outliers_for_hs_chapter

if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(
            "Usage: python run_a3e1_residual_outlier_scan.py <input_dir> <output_dir> <hs_chapter>"
        )
        print("  input_dir: directory of production A_3e files (A_3e_categorised_trade)")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        sys.exit(1)

    input_dir = sys.argv[1]
    output_dir = sys.argv[2]
    hs_chapter = int(sys.argv[3])
    scan_residual_outliers_for_hs_chapter(input_dir, output_dir, hs_chapter)
