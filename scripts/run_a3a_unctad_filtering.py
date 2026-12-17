#!/usr/bin/env python3
"""Run A_3a: UNCTAD Filtering step."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing import A_3a_UNCTAD_filtering

if __name__ == "__main__":
    A_3a_UNCTAD_filtering.filter_unctad_raw_data()
