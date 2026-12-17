"""
Script: run_a7_atlas_mirror.py (A_7 ATLAS mirror - pragmatic ATLAS region expansion)

Purpose:
    Build a mirrored ATLAS-region output from the A_7 REMIND-level merged table
    by broadcasting each REMIND region's CO2 intensities and shares to its
    child ATLAS regions, using the hardcoded mapping in config.yaml
    (atlas_region_mirror.mapping).

Usage:
    pixi run python scripts/run_a7_atlas_mirror.py <remind_level_file> <output_file> \
        <output_file_ext> [<config_path>]

Arguments:
    remind_level_file: Path to the A_7 REMIND-level merged parquet output
    output_file: Path to output ATLAS-mirrored parquet file
    output_file_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/)
    config_path: Optional path to config.yaml (default: config.yaml)

Output:
    Parquet file with ATLAS-region rows mirroring their parent REMIND region's
    CO2 intensity, share, and weighted-intensity columns.
"""

import sys
from pathlib import Path
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_7_CBAM_processing import expand_to_atlas_regions

# --- PATH SETUP END ---


def main():
    """Entry point for A_7 ATLAS mirror rule."""
    if len(sys.argv) < 4 or len(sys.argv) > 5:
        print(
            "Usage: python run_a7_atlas_mirror.py <remind_level_file> <output_file> "
            "<output_file_ext> [<config_path>]"
        )
        print("  remind_level_file: Path to the A_7 REMIND-level merged parquet output")
        print("  output_file: Path to output ATLAS-mirrored parquet file")
        print("  output_file_ext: Path to external copy")
        print("  config_path: Optional path to config.yaml (default: config.yaml)")
        sys.exit(1)

    remind_level_file = sys.argv[1]
    output_file = sys.argv[2]
    output_file_ext = sys.argv[3]
    config_path = sys.argv[4] if len(sys.argv) > 4 else "config.yaml"

    config_file = Path(config_path)
    if not config_file.exists():
        print(f">>> FAILED: Config file not found: {config_file}")
        sys.exit(1)

    with open(config_file, "r") as f:
        config = yaml.safe_load(f) or {}

    atlas_to_remind_map = config.get("atlas_region_mirror", {}).get("mapping", {})
    if not atlas_to_remind_map:
        print(">>> FAILED: No atlas_region_mirror.mapping found in config.yaml")
        sys.exit(1)

    result = expand_to_atlas_regions(
        remind_level_file=remind_level_file,
        atlas_to_remind_map=atlas_to_remind_map,
        output_file=output_file,
        output_file_ext=output_file_ext,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Built ATLAS-mirrored CBAM/REMIND table")
        print(f"    Output: {result}")
        if output_file_ext:
            print(f"    External copy: {output_file_ext}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not build ATLAS-mirrored CBAM/REMIND table")
        sys.exit(1)


if __name__ == "__main__":
    main()
