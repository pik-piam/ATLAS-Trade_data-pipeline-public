"""
Run script for A_11b: Fit Steel-iq supply curves anchored to WorldSteel production.

This is a thin wrapper that calls the processing code in
src/pre_processing/A_11b_steel_iq_supply_curves.py
"""

import sys
from pathlib import Path

# Add src to path
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
sys.path.insert(0, str(repo_root / "src"))

from pre_processing.A_11b_steel_iq_supply_curves import main

if __name__ == "__main__":
    main()
