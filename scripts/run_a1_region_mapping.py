#!/usr/bin/env python3
"""Run A_1: Region Mapping step."""

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from src.pre_processing import A_1_processing_regions

if __name__ == "__main__":
    A_1_processing_regions.process_region_mapping(verbose=True)
