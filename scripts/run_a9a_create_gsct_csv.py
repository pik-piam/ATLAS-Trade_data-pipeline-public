"""
Run script for A_9a: Create GSCT steel supply curves CSV from Excel.

This is a thin wrapper that calls the processing code in src/pre_processing/A_9a_create_gsct_csv.py
"""

import sys
from pathlib import Path

# Add src to path
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
sys.path.insert(0, str(repo_root / "src"))

from pre_processing.A_9a_create_gsct_csv import main

if __name__ == "__main__":
    main()
