"""Create TRACE supply-curve PDF plots by ATLAS region.

This is a thin wrapper that calls the plotting code in src/pre_processing/A_10b_trace_supply_curves_plots_ATLAS.py

This is Stage A_10b_ATLAS of the ATLAS-Trade data pipeline.
"""

import sys
from pathlib import Path

# Add src to path
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
sys.path.insert(0, str(repo_root / "src"))

from pre_processing.A_10b_trace_supply_curves_plots_ATLAS import main

if __name__ == "__main__":
    main()
