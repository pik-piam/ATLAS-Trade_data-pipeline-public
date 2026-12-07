"""
Run script for A_11c: Generate Steel-iq supply curve PDF plots.

This is a thin wrapper that calls the processing code in
src/pre_processing/A_11c_steel_iq_supply_curves_plots.py
"""

import sys
from pathlib import Path

# Add src to path
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
sys.path.insert(0, str(repo_root / "src"))

from pre_processing.A_11c_steel_iq_supply_curves_plots import main

if __name__ == "__main__":
    main()
