"""Process TRACE steel/HBI marginal-cost CSV files into tidy parquet tables (REMIND or ATLAS).

This is a thin wrapper that calls the processing code in src/pre_processing/A_10a_trace_supply_curves.py

This is Stage A_10a of the ATLAS-Trade data pipeline.
Uses Approach B: Loads config.yaml directly in the src module.
"""

import sys
from pathlib import Path

# Add src to path
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
sys.path.insert(0, str(repo_root / "src"))

from pre_processing.A_10a_trace_supply_curves import main

if __name__ == "__main__":
    main()
