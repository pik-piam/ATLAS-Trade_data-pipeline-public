#!/usr/bin/env python3
"""Run A_3d2 cross-country (p_ratio_t/p_ratio_c) correction for a specific HS chapter,
optionally folding in hand-curated manual-review overrides first."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3d2_cross_country_correction import correct_outliers_for_hs_chapter

if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        print(
            "Usage: python run_a3d2_cross_country_correction.py <input_dir> <output_dir> <hs_chapter> [review_csv_path]"
        )
        print("  input_dir: directory of A_3d-schema files (production A_3d_merged_trade)")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        print(
            "  review_csv_path: optional per-chapter manual-review CSV, applied in-memory before correction"
        )
        sys.exit(1)

    input_dir = sys.argv[1]
    output_dir = sys.argv[2]
    hs_chapter = int(sys.argv[3])
    review_csv_path = sys.argv[4] if len(sys.argv) == 5 else None
    correct_outliers_for_hs_chapter(
        input_dir, output_dir, hs_chapter, manual_review_csv_path=review_csv_path
    )
