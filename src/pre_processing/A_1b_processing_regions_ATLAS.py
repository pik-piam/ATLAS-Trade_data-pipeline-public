#!/usr/bin/env python
# coding: utf-8
"""
A_1b: Enhance REMIND H12 region mapping with ATLAS_CODE from ATLAS28_REMIND12 mapping.

This script takes the existing REMIND H12 mapping and adds the ATLAS_CODE column
from the new ATLAS28_REMIND12 mapping file, creating a combined mapping that supports
both region systems.

Input:
- data/processed_data/Remind_H12_unm49_iso3_region_mapping.csv (from A_1)
- data/raw_data/regionmapping_ATLAS28_REMIND12.csv

Output:
- data/processed_data/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv
- data/processed_data/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.json
- (optional) external copy of the CSV, e.g. ../ATLAS-Trade-public/data/model_inputs/...
"""

import pandas as pd
import json
import sys
from pathlib import Path
from typing import Optional

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]  # src/pre_processing -> src -> repo_root
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_1_processing_regions import stack_unm49_fallbacks

USE_DEFS = False
try:
    from config import definitions as defs

    USE_DEFS = True
except Exception:
    USE_DEFS = False

if USE_DEFS:
    OUTPUT_FOLDER = Path(defs.OUTPUT_FOLDER)
    RAW_FOLDER = Path(defs.RAW_FOLDER)
else:
    OUTPUT_FOLDER = Path("data/processed_data")
    RAW_FOLDER = Path("data/raw_data")

# Input/output paths
REMIND_MAPPING_PATH = OUTPUT_FOLDER / "Remind_H12_unm49_iso3_region_mapping.csv"
ATLAS_RAW_PATH = RAW_FOLDER / "regionmapping_ATLAS28_REMIND12.csv"
COMBINED_OUTPUT_CSV = OUTPUT_FOLDER / "Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv"
COMBINED_OUTPUT_JSON = OUTPUT_FOLDER / "Combined_REMIND_ATLAS_unm49_iso3_region_mapping.json"


def enhance_remind_mapping_with_atlas(
    remind_mapping_path: Optional[Path] = None,
    atlas_raw_path: Optional[Path] = None,
    output_csv: Optional[Path] = None,
    output_json: Optional[Path] = None,
    output_csv_ext: Optional[Path] = None,
    verbose: bool = True,
) -> dict:
    """
    Enhance the REMIND H12 region mapping with ATLAS_CODE from the ATLAS28_REMIND12 file.

    Args:
        remind_mapping_path: Path to Remind_H12_unm49_iso3_region_mapping.csv
        atlas_raw_path: Path to regionmapping_ATLAS28_REMIND12.csv
        output_csv: Path for combined CSV output
        output_json: Path for combined JSON output
        output_csv_ext: Optional path for additional copy of combined CSV (e.g., external repo)
        verbose: Whether to print progress information

    Returns:
        dict with 'csv' and 'json' output paths
    """
    # Use provided paths or defaults
    remind_path = Path(remind_mapping_path) if remind_mapping_path else REMIND_MAPPING_PATH
    atlas_path = Path(atlas_raw_path) if atlas_raw_path else ATLAS_RAW_PATH
    csv_out = Path(output_csv) if output_csv else COMBINED_OUTPUT_CSV
    json_out = Path(output_json) if output_json else COMBINED_OUTPUT_JSON
    csv_out_ext = Path(output_csv_ext) if output_csv_ext else None

    # Ensure output directory exists
    csv_out.parent.mkdir(parents=True, exist_ok=True)

    if verbose:
        print(">>> Enhancing REMIND mapping with ATLAS codes...")
        print(f"    REMIND mapping: {remind_path}")
        print(f"    ATLAS raw data: {atlas_path}")
        print(f"    Output CSV: {csv_out}")
        print(f"    Output JSON: {json_out}")

    # Load REMIND mapping
    if not remind_path.exists():
        raise FileNotFoundError(f"REMIND mapping file not found: {remind_path}")

    df_remind = pd.read_csv(remind_path, sep=None, engine="python")
    if verbose:
        print(
            f"    Loaded REMIND mapping: {len(df_remind)} rows, columns: {list(df_remind.columns)}"
        )

    # Load ATLAS mapping
    if not atlas_path.exists():
        raise FileNotFoundError(f"ATLAS raw mapping file not found: {atlas_path}")

    # Load only the columns we need: CountryCode (ISO3) and ATLAS_code
    df_atlas = pd.read_csv(atlas_path, sep=None, engine="python")
    if verbose:
        print(f"    Loaded ATLAS mapping: {len(df_atlas)} rows, columns: {list(df_atlas.columns)}")

    # Extract ISO3 to ATLAS_CODE mapping
    # The ATLAS file has: X, CountryCode, R, ATLAS, ATLAS_code, BlocsB
    # We need CountryCode -> ATLAS_code
    atlas_code_map = df_atlas.set_index("CountryCode")["ATLAS_code"].to_dict()

    if verbose:
        print(f"    ATLAS code mapping: {len(atlas_code_map)} country codes mapped")

    # Add ATLAS_CODE column to REMIND mapping by matching on iso3
    df_remind["ATLAS_CODE"] = df_remind["iso3"].map(atlas_code_map)

    # Check for missing mappings
    missing_atlas = df_remind[df_remind["ATLAS_CODE"].isna()]["iso3"].tolist()
    if missing_atlas:
        print(
            f"    Warning: {len(missing_atlas)} ISO3 codes missing ATLAS_CODE: {missing_atlas[:10]}..."
        )

    # Reorder columns to place ATLAS_CODE right after RegionCode
    columns = list(df_remind.columns)
    if "ATLAS_CODE" in columns:
        # Remove ATLAS_CODE from its current position
        columns.remove("ATLAS_CODE")
        # Find position of RegionCode and insert ATLAS_CODE after it
        if "RegionCode" in columns:
            region_code_index = columns.index("RegionCode")
            columns.insert(region_code_index + 1, "ATLAS_CODE")
        else:
            # If RegionCode not found, place at beginning after iso3
            if "iso3" in columns:
                iso3_index = columns.index("iso3")
                columns.insert(iso3_index + 1, "ATLAS_CODE")
        df_remind = df_remind[columns]

    # Save enhanced CSV
    df_remind.to_csv(csv_out, index=False)
    if verbose:
        print(f"    Saved combined CSV: {csv_out}")

    # Also save to external repo if specified
    if csv_out_ext:
        csv_out_ext.parent.mkdir(parents=True, exist_ok=True)
        df_remind.to_csv(csv_out_ext, index=False)
        if verbose:
            print(f"    Saved to external repo: {csv_out_ext}")

    # Save JSON cache with both region codes
    try:
        # Ensure unm49 is a zero-padded string for JSON keys
        # include unm49_fallback codes as keys (e.g. GBR 826 used by BACI)
        cache_df = stack_unm49_fallbacks(df_remind)

        # Select columns for cache: iso3, RegionCode, ATLAS_CODE, and name columns
        name_cols = [c for c in cache_df.columns if c.startswith("name_")]
        cache_cols = ["iso3", "RegionCode", "ATLAS_CODE"] + name_cols
        cache_cols = [c for c in cache_cols if c in cache_df.columns]

        cache_dict = cache_df.set_index("unm49")[cache_cols].to_dict(orient="index")

        with open(json_out, "w", encoding="utf-8") as jf:
            json.dump(cache_dict, jf, ensure_ascii=False, indent=2)

        if verbose:
            print(f"    Saved combined JSON cache: {json_out}")
    except Exception as e:
        print(f"    Failed to write JSON cache: {e}")

    # Summary statistics
    if verbose:
        print("\n>>> Combined Mapping Summary:")
        print(f"    Total countries: {len(df_remind)}")
        print(f"    Countries with ATLAS_CODE: {df_remind['ATLAS_CODE'].notna().sum()}")
        print(f"    Countries without ATLAS_CODE: {df_remind['ATLAS_CODE'].isna().sum()}")
        print(f"    Unique REMIND regions: {df_remind['RegionCode'].nunique()}")
        print(f"    Unique ATLAS regions: {df_remind['ATLAS_CODE'].nunique()}")

    result = {"csv": str(csv_out), "json": str(json_out)}
    if csv_out_ext:
        result["csv_ext"] = str(csv_out_ext)
    return result


if __name__ == "__main__":
    enhance_remind_mapping_with_atlas(verbose=True)
