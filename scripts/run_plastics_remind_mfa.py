"""
Script: run_plastics_remind_mfa.py (A_4c / A_6c - plastics remind-mfa ingest)

Purpose:
    Process one remind-mfa plastics CSV (fabrication demand or production)
    into a model-input parquet and copy it to the ATLAS-Trade repo.

    Stage A_6c (mode=fabrication): primary_market__fabrication.csv
        -> A_6c_plastics_fabrication_data_REMIND.parquet (Time, region, value_mt)
    Stage A_4c (mode=production):  production_by_region_year.csv
        -> A_4c_plastics_production_REMIND.parquet (Year, region, category, quantity)

Usage:
    pixi run python scripts/run_plastics_remind_mfa.py <mode> <input_file> \
        <output_local> <output_external>

Arguments:
    mode: "fabrication" (A_6c) or "production" (A_4c)
    input_file: Path to the remind-mfa CSV file
    output_local: Path to local output parquet file
    output_external: Path to external output parquet file (ATLAS-Trade)
"""

import shutil
import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_6c_plastics_remind_mfa import process_plastics_remind_mfa

# --- PATH SETUP END ---


def main():
    """Entry point for the A_4c / A_6c rules."""
    if len(sys.argv) != 5:
        print(
            "Usage: python run_plastics_remind_mfa.py <mode> <input_file> "
            "<output_local> <output_external>"
        )
        print("  mode: 'fabrication' (A_6c) or 'production' (A_4c)")
        print("  input_file: Path to the remind-mfa CSV file")
        print("  output_local: Path to local output parquet file")
        print("  output_external: Path to external output parquet file")
        sys.exit(1)

    mode = sys.argv[1]
    input_file = sys.argv[2]
    output_local = sys.argv[3]
    output_external = sys.argv[4]

    result = process_plastics_remind_mfa(
        input_file=input_file,
        output_file=output_local,
        mode=mode,
        verbose=True,
    )

    if result:
        Path(output_external).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(output_local, output_external)
        print(f"\n>>> SUCCESS: Processed plastics remind-mfa data ({mode})")
        print(f"    Output (local): {output_local}")
        print(f"    Output (external): {output_external}")
        sys.exit(0)
    else:
        print(f"\n>>> FAILED: Could not process plastics remind-mfa data ({mode})")
        sys.exit(1)


if __name__ == "__main__":
    main()
