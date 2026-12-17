"""
Run script for A_7b: Steel-iq bottom-up CO2 intensity.

This is a thin wrapper that calls the processing code in
src/pre_processing/A_7b_steel_iq_CO2_intensity.py
"""

import sys
from pathlib import Path

# Add src to path
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
sys.path.insert(0, str(repo_root / "src"))

from pre_processing.A_7b_steel_iq_CO2_intensity import main

if __name__ == "__main__":
    main()
