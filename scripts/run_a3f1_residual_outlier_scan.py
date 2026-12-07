#!/usr/bin/env python3
"""Run the A_3f1 residual-outlier side-report scan for a specific region_type."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing.A_3f1_residual_outlier_scan import scan_a3f_residual_outliers

if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(
            "Usage: python run_a3f1_residual_outlier_scan.py <model_inputs_dir> <output_file> <region_type>"
        )
        print("  model_inputs_dir: directory of production A_3f files (data/model_inputs)")
        print("  output_file: path to write the flagged-rows parquet to")
        print("  region_type: e.g. REMIND or ATLAS")
        sys.exit(1)

    model_inputs_dir = sys.argv[1]
    output_file = Path(sys.argv[2])
    region_type = sys.argv[3]

    output_file.parent.mkdir(parents=True, exist_ok=True)
    flagged = scan_a3f_residual_outliers(model_inputs_dir, region_type)
    print(f"   Residual outliers flagged: {len(flagged):,}")
    flagged.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved: {output_file}")
