#!/usr/bin/env python3
"""Run A_1b: Enhance REMIND mapping with ATLAS codes.

Usage:
    pixi run python scripts/run_a1b_region_mapping_ATLAS.py [<output_csv_ext>]

Arguments:
    output_csv_ext: Optional path for an additional copy of the combined CSV
        (e.g., ../ATLAS-Trade-public/data/model_inputs/...)
"""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing import A_1b_processing_regions_ATLAS

if __name__ == "__main__":
    output_csv_ext = sys.argv[1] if len(sys.argv) > 1 else None
    A_1b_processing_regions_ATLAS.enhance_remind_mapping_with_atlas(
        output_csv_ext=output_csv_ext, verbose=True
    )
