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

# Broad pre-filter: union of ALL unctad.hs_codes_* lists, so this expensive bulk filter captures
# the full universe of defined materials and need not be re-run when the active set is toggled.
ALL_HS_CODES = utils.get_all_hs4_codes(CONFIG)

print(f">>> Loaded {len(ALL_HS_CODES)} HS codes from config.yaml")

# --- PATH SETUP END ---


def filter_oecd_bulk_by_hs_codes(oecd_bulk_file, output_file):
    """
    Filter OECD ITIC2026 bulk file to only HS codes defined in config.yaml unctad section.

    This reduces the bulk file size before year/HS chapter filtering in A_3b.

    Args:
        oecd_bulk_file: str - Path to OECD_ITIC2026_bulkfile.csv
        output_file: str - Path to output parquet file (filtered by HS codes)

    Returns:
        Path to output parquet file
    """
    print(">>> Filtering OECD Transit Costs By HS Codes from Config...")

    # Load OECD bulk file
    input_file = Path(oecd_bulk_file)

    if not input_file.exists():
        print(f"Error: OECD input file not found: {input_file}")
        return None

    print(f"    Loading OECD bulk file from {input_file.name}...")

    # Read CSV in chunks to handle large file
    chunk_size = 500_000
    reader = pd.read_csv(
        input_file,
        chunksize=chunk_size,
        usecols=["reporter", "partner", "year", "product", "margin"],
    )

    filtered_data = []
    total_rows = 0
    filtered_rows = 0
    chunk_count = 0

    for chunk in reader:
        chunk_count += 1
        total_rows += len(chunk)

        # Extract HS4 from product column (HS17_XXXX format)
        chunk["product"] = chunk["product"].astype(str)
        chunk["HS4"] = pd.to_numeric(
            chunk["product"].str.extract(r"(\d{4})", expand=False), errors="coerce"
        ).astype(
            "Int64"
        )  # nullable integer type

        # Filter to HS codes defined in config
        chunk = chunk[chunk["HS4"].isin(ALL_HS_CODES)].copy()

        if not chunk.empty:
            filtered_rows += len(chunk)
            # Select and rename columns for downstream use
            chunk = chunk.rename(
                columns={
                    "reporter": "imp_iso3",
                    "partner": "exp_iso3",
                    "year": "year",
                    "margin": "transport_ad_valorem",
                    "HS4": "hs4",
                }
            )
            # Keep minimal columns
            filtered_data.append(
                chunk[["year", "exp_iso3", "imp_iso3", "hs4", "transport_ad_valorem"]]
            )

        if chunk_count % 5 == 0:
            print(f"    Processed {total_rows:,} rows ({filtered_rows:,} filtered so far)...")

    print(
        f"    Rows filtered: {filtered_rows:,}/{total_rows:,} ({100*filtered_rows/total_rows:.1f}%)"
    )

    if not filtered_data:
        print("No data after filtering by HS codes")
        return None

    # Combine all chunks
    df_filtered = pd.concat(filtered_data, ignore_index=True)

    # Remove duplicates
    df_filtered = df_filtered.drop_duplicates(
        subset=["year", "exp_iso3", "imp_iso3", "hs4"], keep="first"
    )
    print(f"    After deduplication: {len(df_filtered):,} rows")

    # Convert string columns to standard Python strings (fix Arrow encoding issue with fastparquet)
    for col in ["exp_iso3", "imp_iso3"]:
        if col in df_filtered.columns and df_filtered[col].dtype == "object":
            df_filtered[col] = df_filtered[col].astype(str)

    # Save as parquet
    out_file = Path(output_file)
    os.makedirs(out_file.parent, exist_ok=True)
    df_filtered.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"    Saved: {out_file}")
    print(f"    File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"    Rows: {len(df_filtered):,}")
    print(f"    Columns: {list(df_filtered.columns)}")

    return out_file


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python A_3a_OECD_filtering_bulk.py <oecd_bulk_file> <output_parquet>")
        print("  oecd_bulk_file: Path to OECD_ITIC2026_bulkfile.csv")
        print("  output_parquet: Path to output parquet file (filtered by HS codes)")
        sys.exit(1)

    oecd_bulk_file = sys.argv[1]
    output_parquet = sys.argv[2]

    filter_oecd_bulk_by_hs_codes(oecd_bulk_file, output_parquet)
