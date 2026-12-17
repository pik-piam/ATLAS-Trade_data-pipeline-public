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
UNCTAD_TRANSPORT_COST_PARAM = TRANSPORT_PARAMS.get(
    "UNCTAD_transport_param", "Ad-valorem freight rate"
)
UNCTAD_TRANSPORT_COST_PARAM_BACKUP = TRANSPORT_PARAMS.get(
    "UNCTAD_transport_param_backup", "Per-unit freight rate (US$/kg)"
)

# Active HS4 keep-list (union of unctad.active_hs_code_lists) -- the single source of truth for
# which HS codes the per-chapter transport-cost filter keeps.
KEEP_HS4 = utils.get_active_hs4_codes(CONFIG)

# --- PATH SETUP END ---


def filter_unctad_steel_by_year_hs(input_file, output_file, year, hs_chapter):
    """
    Load and filter UNCTAD transport costs for a specific year and HS2 chapter.

    This is the parameterized version for modular execution (Snakemake workflow).

    Args:
        input_file: str - Path to filtered_transport_costs_{year}.csv from A_3a
        output_file: str - Path to output parquet file
        year: int - Transport year (2016-2021)
        hs_chapter: int - HS2 chapter code (26, 72, 73)

    Returns:
        Path to output parquet file: A_3b_UNCTAD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet
    """
    print(f">>> Filtering Transport Costs for HS{hs_chapter}, Year {year}...")

    # Define columns to keep
    required_columns = [
        "Year",
        "Origin_ISO3",
        "Origin_Region",
        "Destination_ISO3",
        "Destination_Region",
        "HS4",
        "FOB value (US$)",
        UNCTAD_TRANSPORT_COST_PARAM,
        UNCTAD_TRANSPORT_COST_PARAM_BACKUP,
    ]

    # Mapping for column renaming
    column_rename_map = {
        "Year": "year",
        "Origin_ISO3": "exp_iso3",
        "Origin_Region": "exp_region",
        "Destination_ISO3": "imp_iso3",
        "Destination_Region": "imp_region",
        "HS4": "hs4",
    }

    # Load raw transport data for the specific year
    input_file = Path(input_file)

    if not input_file.exists():
        print(f"Error: Input file not found: {input_file}")
        return None

    print(f"    Loading data from {input_file.name}...")

    # Read CSV in chunks and filter by HS4
    chunk_size = 500_000
    reader = pd.read_csv(input_file, chunksize=chunk_size)

    year_data = []
    for chunk in reader:
        # Extract HS4 from Product code (first 4 digits)
        chunk["Product"] = chunk["Product"].astype(str)
        chunk["HS4"] = chunk["Product"].str[:4].astype(int, errors="ignore")

        # Get HS4 codes that belong to this HS2 chapter
        # HS2 chapter = HS4 // 100
        hs4_list = [hs4 for hs4 in KEEP_HS4 if hs4 // 100 == hs_chapter]

        # Filter to relevant HS4 codes for this chapter
        chunk = chunk[chunk["HS4"].isin(hs4_list)].copy()

        if not chunk.empty:
            # Select only required columns
            cols_to_keep = [c for c in required_columns if c in chunk.columns]
            chunk = chunk[cols_to_keep]
            # Rename columns to standardized names
            chunk = chunk.rename(columns=column_rename_map)
            year_data.append(chunk)

    if not year_data:
        print(f"No data after filtering for HS{hs_chapter} in {year}")
        return None

    # Combine chunks
    df_filtered = pd.concat(year_data, ignore_index=True)
    print(f"    Loaded {len(df_filtered):,} rows for HS{hs_chapter}")

    # Convert string columns to object dtype to avoid encoding issues
    for col in df_filtered.select_dtypes(include=["string"]).columns:
        df_filtered[col] = df_filtered[col].astype(object)

    # Save filtered data as parquet
    out_file = Path(output_file)
    os.makedirs(out_file.parent, exist_ok=True)
    df_filtered.to_parquet(out_file, index=False, compression="snappy")

    print(f"    Saved: {out_file}")
    print(f"    File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"    Rows: {len(df_filtered):,}")

    return out_file


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(
            "Usage: python A_3b_UNCTAD_filtering_steel.py <input_csv> <output_parquet> <year> <hs_chapter>"
        )
        print("  Note: This script is typically called by the runner script.")
        print(
            "  For standalone usage, year and hs_chapter can also be extracted from output filename."
        )
        sys.exit(1)

    input_csv = sys.argv[1]
    output_parquet = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    filter_unctad_steel_by_year_hs(input_csv, output_parquet, year, hs_chapter)
