import sys
import os
from pathlib import Path
import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# Load config.yaml at module level
with open(repo_root / "config.yaml") as f:
    CONFIG = yaml.safe_load(f)

# Extract configuration
TRANSPORT_PARAMS = CONFIG.get("transport_params", {})
OECD_TRANSPORT_PARAM = TRANSPORT_PARAMS.get("OECD_transport_param", "OECD_transport_ad-valorem")
USD_CONSTANT_YEAR = CONFIG.get("years", {}).get("usd_constant", 2017)

# Active HS4 keep-list (union of unctad.active_hs_code_lists) -- the single source of truth for
# which HS codes the per-chapter transport-cost filter keeps.
KEEP_HS4 = utils.get_active_hs4_codes(CONFIG)

# --- PATH SETUP END ---


def filter_oecd_steel_by_year_hs(oecd_filtered_file, output_file, year, hs_chapter):
    """
    Load and filter OECD transport costs for a specific year and HS2 chapter.

    This processes the pre-filtered OECD file (from A_3a which filters by HS codes):
    Uses the filtered parquet as input to avoid re-processing the massive bulk file.

    Args:
        oecd_filtered_file: str - Path to A_3a filtered parquet file (already filtered by HS codes)
        output_file: str - Path to output parquet file
        year: int - Year to filter for
        hs_chapter: int - HS2 chapter code (26, 72, 73)

    Returns:
        Path to output parquet file: A_3b_OECD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet
    """
    print(f">>> Filtering OECD Transport Costs for HS{hs_chapter}, Year {year}...")

    # Load pre-filtered OECD file (already filtered by HS codes in A_3a)
    input_file = Path(oecd_filtered_file)

    if not input_file.exists():
        print(f"Error: OECD filtered file not found: {input_file}")
        return None

    # HS4 codes that belong to this HS2 chapter (HS2 chapter = HS4 // 100)
    hs4_list = [hs4 for hs4 in KEEP_HS4 if hs4 // 100 == hs_chapter]
    if not hs4_list:
        print(f"No HS4 codes configured for HS{hs_chapter}")
        return None

    # Push the year/HS filters into the parquet read so only the matching rows are
    # pulled into memory. The A_3a bulk file has ~66M rows; loading it in full here
    # (once per year/HS job, many running in parallel) exhausts RAM.
    print(f"    Loading OECD filtered file from {input_file.name} (year={year}, HS{hs_chapter})...")
    df_filtered = pd.read_parquet(
        input_file,
        engine="pyarrow",
        filters=[("year", "==", year), ("hs4", "in", hs4_list)],
    )
    print(f"    Loaded {len(df_filtered):,} matching rows from A_3a filtered output")

    if df_filtered.empty:
        print(f"No data after filtering for HS{hs_chapter} in {year}")
        return None

    print(f"    Rows after HS{hs_chapter} filtering: {len(df_filtered):,}")

    # Rename columns to match expected structure
    df_filtered = df_filtered.rename(columns={"transport_ad_valorem": "OECD_transport_ad-valorem"})

    # Convert margin from % to decimal (e.g., 5.93 -> 0.0593)
    df_filtered["OECD_transport_ad-valorem"] = df_filtered["OECD_transport_ad-valorem"] / 100.0

    # Store constant USD version (same as current for OECD, not FOB-weighted like UNCTAD)
    const_col_name = f"OECD_transport_ad-valorem_CONST_{USD_CONSTANT_YEAR}"
    df_filtered[const_col_name] = df_filtered["OECD_transport_ad-valorem"]

    # Select only required columns
    required_cols = [
        "year",
        "exp_iso3",
        "imp_iso3",
        "hs4",
        "OECD_transport_ad-valorem",
        const_col_name,
    ]
    df_filtered = df_filtered[[c for c in required_cols if c in df_filtered.columns]].copy()

    # Remove duplicates (reporter-partner-product combinations)
    df_filtered = df_filtered.drop_duplicates(
        subset=["year", "exp_iso3", "imp_iso3", "hs4"], keep="first"
    )
    print(f"    After deduplication: {len(df_filtered):,} rows")

    # Load region mapping and apply iso3_to_region function
    print("    Mapping ISO3 codes to regions...")
    # Region mapping file location (standard output folder)
    region_map_file = (
        repo_root / "data" / "processed_data" / "Remind_H12_unm49_iso3_region_mapping.csv"
    )
    if not region_map_file.exists():
        print(f"Warning: Region mapping file not found: {region_map_file}")
        print("Using manual mapping instead")
        # Fallback: manual mapping if utils function not available
        df_mapping = None
    else:
        df_mapping = utils.load_and_clean_region_map(str(region_map_file))

    if df_mapping is not None:
        # Rename ISO3 columns temporarily for iso3_to_region function
        df_filtered = df_filtered.rename(columns={"exp_iso3": "i", "imp_iso3": "j"})
        # Apply iso3_to_region function which adds exp_region, imp_region columns
        df_filtered = utils.iso3_to_region(df_filtered, df_mapping)
        # Restore original column names
        df_filtered = df_filtered.drop(columns=["i", "j"])

    print("    Regions mapped")

    # Convert string columns to object dtype to avoid fastparquet encoding issues
    for col in df_filtered.select_dtypes(include=["string"]).columns:
        df_filtered[col] = df_filtered[col].astype(object)

    # Save filtered data as parquet
    out_file = Path(output_file)
    os.makedirs(out_file.parent, exist_ok=True)
    df_filtered.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"    Saved: {out_file}")
    print(f"    File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"    Rows: {len(df_filtered):,}")
    print(f"    Columns: {list(df_filtered.columns)}")

    return out_file


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python A_3b_OECD_filtering_steel.py <oecd_bulk_file> <output_parquet> <year> <hs_chapter>"
        )
        print("  oecd_bulk_file: Path to OECD_ITIC2026_bulkfile.csv")
        print("  output_parquet: Path to output parquet file")
        print("  year: Year to filter for")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        sys.exit(1)

    oecd_input_file = sys.argv[1]
    output_parquet = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    filter_oecd_steel_by_year_hs(oecd_input_file, output_parquet, year, hs_chapter)
