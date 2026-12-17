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

# --- PATH SETUP END ---
# Note: defs is only used in filter_baci_data() (batch mode for testing).
# filter_baci_data_by_year_hs() receives all paths from Snakemake as arguments.

# Load config for additional region columns
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)


def _write_empty_baci_output(output_file, hs_chapter, year):
    """Write an empty parquet with the expected final schema when nothing matched."""
    base_cols = {
        "year": "int32",
        "hs4": "int32",
        "k": "int32",
        "exp_iso3": "string",
        "exp_region": "string",
        "imp_iso3": "string",
        "imp_region": "string",
        "v": "float64",
        "q": "float64",
    }
    additional_region_columns = CONFIG.get("additional_region_columns", {})
    for suffix in additional_region_columns.values():
        base_cols[f"exp_region_{suffix}"] = "string"
        base_cols[f"imp_region_{suffix}"] = "string"

    empty_df = pd.DataFrame({c: pd.Series([], dtype=t) for c, t in base_cols.items()})
    empty_df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved HS{hs_chapter} Y{year}: 0 rows (empty file)")


def filter_baci_data_by_year_hs(
    baci_input, region_map_file, output_file, year, hs_chapter, region_col="RegionCode"
):
    """
    Filter the bulk-filtered BACI trade parquet (see A_2_BACI_filtering_bulk) for a
    specific HS2 chapter and map exporter/importer UNM49 codes to regions.

    Args:
        baci_input (str): Path to the local bulk-filtered parquet (all HS chapters, one year)
        region_map_file (str): Path to region mapping CSV file
        output_file (str): Path to output parquet file
        year (int): Year to filter (e.g., 2000)
        hs_chapter (int): HS2 chapter code (e.g., 72 for Iron & Steel)
        region_col (str): Region column to use for mapping (default "RegionCode")

    Output: parquet with columns [year, hs4, k, exp_iso3, exp_region, imp_iso3, imp_region, v, q]
    """
    print(
        f">>> Filtering BACI Data for Year {year}, HS2 Chapter {hs_chapter}, Region: {region_col}..."
    )

    # Convert to Path objects
    baci_file = Path(baci_input)
    output_file = Path(output_file)

    if not baci_file.exists():
        print(f"Error: BACI file not found: {baci_file}")
        return None

    os.makedirs(output_file.parent, exist_ok=True)

    # Read the local bulk parquet with predicate pushdown - only rows for this HS chapter are
    # materialized, so this is cheap even though the bulk file covers all configured chapters.
    # Range matches the original hs2 = k // 10000 floor-division equality exactly (unlike BACI
    # tariffs' get_hs2_range, BACI trade's chapter boundary is NOT offset by +100).
    min_hs6, max_hs6 = hs_chapter * 10000, hs_chapter * 10000 + 9999
    df_filtered = pd.read_parquet(
        baci_file,
        engine="pyarrow",
        filters=[("k", ">=", min_hs6), ("k", "<=", max_hs6)],
    )

    if df_filtered.empty:
        print(f"   Warning: No data found for HS2 chapter {hs_chapter} in year {year}")
        _write_empty_baci_output(output_file, hs_chapter, year)
        return output_file

    print(f"   Loaded {len(df_filtered):,} rows for HS2 {hs_chapter}")

    # ---------------------------------------------------------
    # Region Mapping
    # ---------------------------------------------------------
    print(f"   Mapping regions using {region_col} column...")
    df_regions = utils.load_and_clean_region_map(region_map_file)
    df_mapped = utils.map_regions_to_trade(df_filtered, df_regions, region_col=region_col)

    # Filter out trades where regions are unknown (report what is lost)
    unmapped = df_mapped["exp_region"].isna() | df_mapped["imp_region"].isna()
    if unmapped.any():
        codes = sorted(
            set(df_mapped.loc[df_mapped["exp_region"].isna(), "i"])
            | set(df_mapped.loc[df_mapped["imp_region"].isna(), "j"])
        )
        print(
            f"   Warning: dropping {unmapped.sum():,} rows ({df_mapped.loc[unmapped, 'q'].sum():,.0f} t) "
            f"with unmapped BACI country codes: {codes}"
        )
    df_mapped = df_mapped[~unmapped]

    if df_mapped.empty:
        _write_empty_baci_output(output_file, hs_chapter, year)
        return output_file

    # Drop country codes
    df_mapped = df_mapped.drop(columns=["i", "j"])

    # Reorder columns - include additional region columns if they exist
    base_cols = ["year", "hs4", "k", "exp_iso3", "exp_region", "imp_iso3", "imp_region", "v", "q"]

    # Get additional region column suffixes from config
    additional_region_columns = CONFIG.get("additional_region_columns", {})
    additional_cols = []
    for suffix in additional_region_columns.values():
        additional_cols.extend([f"exp_region_{suffix}", f"imp_region_{suffix}"])

    final_cols = base_cols + [c for c in additional_cols if c in df_mapped.columns]
    df_mapped = df_mapped[final_cols]

    # ---------------------------------------------------------
    # Save as Parquet
    # ---------------------------------------------------------
    os.makedirs(output_file.parent, exist_ok=True)
    df_mapped.to_parquet(output_file, index=False, compression="snappy")

    print(f"   Saved: {output_file}")
    print(
        f"   Rows: {len(df_mapped):,}, File size: {os.path.getsize(output_file) / 1024**2:.1f} MB"
    )

    return output_file


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python A_2_BACI_filtering.py <baci_input> <region_map_file> <output_file> <year> <hs_chapter>"
        )
        print("  baci_input: Path to input BACI CSV file")
        print("  region_map_file: Path to region mapping CSV file")
        print("  output_file: Path to output parquet file")
        print("  year: Year to filter (e.g., 2000)")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        sys.exit(1)

    baci_input = sys.argv[1]
    region_map_file = sys.argv[2]
    output_file = sys.argv[3]
    year = int(sys.argv[4])
    hs_chapter = int(sys.argv[5])

    filter_baci_data_by_year_hs(baci_input, region_map_file, output_file, year, hs_chapter)
