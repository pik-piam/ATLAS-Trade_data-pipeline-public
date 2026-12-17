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


# Load config.yaml at module level
with open(repo_root / "config.yaml") as f:
    CONFIG = yaml.safe_load(f)

# Extract configuration
TRANSPORT_PARAMS = CONFIG.get("transport_params", {})
OECD_TRANSPORT_PARAM = TRANSPORT_PARAMS.get("OECD_transport_param", "OECD_transport_ad-valorem")
USD_CONSTANT_YEAR = CONFIG.get("years", {}).get("usd_constant", 2017)

# --- PATH SETUP END ---


def aggregate_oecd_by_year_hs(input_parquet, output_parquet, year, hs_chapter):
    """
    Load and aggregate OECD transport costs to regional level for a specific year and HS2 chapter.

    This follows the same structure as A_3c_UNCTAD_aggregation.py but for OECD data.

    Args:
        input_parquet: str - Path to A_3b_OECD filtered parquet file
        output_parquet: str - Path to output parquet file
        year: int - Year
        hs_chapter: int - HS2 chapter code (26, 72, 73)

    Returns:
        Path to output parquet file: A_3c_OECD_regional_transport_costs_steel_HS{hs}_Y{year}.parquet
    """
    print(
        f">>> Aggregating OECD Transport Costs to Regional Level (HS{hs_chapter}, Year {year})..."
    )

    # Load year/HS-specific filtered data from A_3b_OECD output
    parquet_file = Path(input_parquet)

    if not parquet_file.exists():
        print(f"Error: OECD parquet file not found: {parquet_file}")
        print("Please run A_3b_OECD_filtering_steel() first.")
        return None

    df_all = pd.read_parquet(parquet_file, engine="pyarrow")
    print(f"    Loaded {len(df_all):,} rows from A_3b_OECD output")
    print(f"    Columns: {list(df_all.columns)}")

    # Get OECD transport cost parameter name
    transport_cost_param = "OECD_transport_ad-valorem"
    const_backup_name = f"OECD_transport_ad-valorem_CONST_{USD_CONSTANT_YEAR}"

    if transport_cost_param not in df_all.columns:
        print(f"Error: Expected column '{transport_cost_param}' not found")
        print(f"Available columns: {list(df_all.columns)}")
        return None

    print(f">>> Calculating Average Transport Costs for HS{hs_chapter}, Year {year}...")

    # Group by regional level (regional trade routes)
    # OECD data doesn't have quantity/value like UNCTAD, so we take the average transport cost
    grouped = df_all.groupby(["hs4", "year", "exp_region", "imp_region"], as_index=False).agg(
        {transport_cost_param: "mean", const_backup_name: "mean"}
    )

    print(f"    Aggregated to {len(grouped):,} regional routes")

    # Finalize aggregation
    final_df = grouped.copy()

    # Select required output columns
    output_cols = [
        "hs4",
        "exp_region",
        "imp_region",
        "year",
        transport_cost_param,
        const_backup_name,
    ]
    final_df = final_df[output_cols].copy()

    # Convert year to int
    final_df["year"] = final_df["year"].astype(int)

    print(f">>> Saving Regional Aggregation for HS{hs_chapter}, Year {year}...")

    out_file = Path(output_parquet)
    os.makedirs(out_file.parent, exist_ok=True)
    final_df.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"    Saved: {out_file}")
    print(f"    File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"    Rows: {len(final_df):,}")
    print(f"    Columns: {list(final_df.columns)}")

    return out_file


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python A_3c_OECD_aggregation.py <input_parquet> <output_parquet> <year> <hs_chapter>"
        )
        print("  input_parquet: Path to A_3b_OECD filtered parquet file")
        print("  output_parquet: Path to output parquet file")
        print("  year: Year")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        sys.exit(1)

    input_parquet = sys.argv[1]
    output_parquet = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    aggregate_oecd_by_year_hs(input_parquet, output_parquet, year, hs_chapter)
