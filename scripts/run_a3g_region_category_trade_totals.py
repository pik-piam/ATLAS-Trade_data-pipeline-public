import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import config.definitions as defs

# --- PATH SETUP END ---


def calculate_region_category_totals(verbose: bool = True):
    """
    Load regional aggregated bilateral trade data from A_3f and calculate:
    - Total exports for each exporter region (i) and category
    - Total imports for each importer region (j) and category

    Combines these into a single output file with columns:
    - year (t)
    - region (i)
    - category
    - total_exports_q (quantity in tons)
    - total_exports_v (value in current USD)
    - total_imports_q (quantity in tons)
    - total_imports_v (value in current USD)

    Returns:
        Tuple of (output_file, dataframe)
    """
    print(">>> Calculating Region-Category Trade Totals...")

    # ---------------------------------------------------------
    # STEP 1: Load Regional Aggregated Trade Data
    # ---------------------------------------------------------
    print(">>> 1. Loading Regional Aggregated Trade Data from A_3f...")

    trade_file = (
        defs.FINAL_OUTPUT / "A_3f_categorised_regional_bilateral_trade_and_transport_costs.parquet"
    )
    if not trade_file.exists():
        print(f"Error: Regional trade file not found: {trade_file}")
        print("Please run A_3f_regional_aggregation.py first.")
        return None, None

    df_trade = pd.read_parquet(trade_file, engine="fastparquet")
    print(f"   Loaded {len(df_trade):,} rows")
    print(f"   Columns: {list(df_trade.columns)}")
    print(f"   Year range: {df_trade['year'].min()} to {df_trade['year'].max()}")
    print(
        f"   Unique regions: {df_trade['exp_region'].nunique() + df_trade['imp_region'].nunique()}"
    )
    print(f"   Unique categories: {df_trade['category'].nunique()}")

    # ---------------------------------------------------------
    # STEP 2: Calculate Total Exports by Region and Category
    # ---------------------------------------------------------
    print(">>> 2. Calculating Total Exports by Region and Category...")

    exports = (
        df_trade.groupby(["year", "exp_region", "category"], as_index=False)
        .agg({"q": "sum", "v": "sum"})  # Total quantity exported  # Total value exported
        .rename(columns={"exp_region": "region", "q": "total_exports_q", "v": "total_exports_v"})
    )

    print(f"   Calculated {len(exports):,} export records")

    # ---------------------------------------------------------
    # STEP 3: Calculate Total Imports by Region and Category
    # ---------------------------------------------------------
    print(">>> 3. Calculating Total Imports by Region and Category...")

    imports = (
        df_trade.groupby(["year", "imp_region", "category"], as_index=False)
        .agg({"q": "sum", "v": "sum"})  # Total quantity imported  # Total value imported
        .rename(columns={"imp_region": "region", "q": "total_imports_q", "v": "total_imports_v"})
    )

    print(f"   Calculated {len(imports):,} import records")

    # ---------------------------------------------------------
    # STEP 4: Merge Exports and Imports
    # ---------------------------------------------------------
    print(">>> 4. Merging Export and Import Data...")

    # Get all regions and categories
    all_regions = sorted(
        set(df_trade["exp_region"].unique()) | set(df_trade["imp_region"].unique())
    )
    all_categories = sorted(df_trade["category"].unique())
    all_years = sorted(df_trade["year"].unique())

    # Create a complete index for all combinations
    from itertools import product

    complete_index = pd.DataFrame(
        [
            {"year": year, "region": region, "category": category}
            for year, region, category in product(all_years, all_regions, all_categories)
        ]
    )

    print(f"   Complete index: {len(complete_index):,} combinations")
    print(
        f"   ({len(all_years)} years × {len(all_regions)} regions × {len(all_categories)} categories)"
    )

    # Merge exports and imports onto the complete index
    df_result = complete_index.merge(exports, on=["year", "region", "category"], how="left").merge(
        imports, on=["year", "region", "category"], how="left"
    )

    # Fill NaN with 0 (regions with no trade for a category)
    df_result["total_exports_q"] = df_result["total_exports_q"].fillna(0)
    df_result["total_exports_v"] = df_result["total_exports_v"].fillna(0)
    df_result["total_imports_q"] = df_result["total_imports_q"].fillna(0)
    df_result["total_imports_v"] = df_result["total_imports_v"].fillna(0)

    print(f"   Merged result: {len(df_result):,} rows")

    # ---------------------------------------------------------
    # STEP 5: Calculate Trade Balance
    # ---------------------------------------------------------
    print(">>> 5. Calculating Trade Balances...")

    df_result["trade_balance_q"] = df_result["total_exports_q"] - df_result["total_imports_q"]
    df_result["trade_balance_v"] = df_result["total_exports_v"] - df_result["total_imports_v"]

    # ---------------------------------------------------------
    # STEP 6: Calculate Net Trade Values (absolute)
    # ---------------------------------------------------------
    print(">>> 6. Calculating Net Trade...")

    # Average price indicators
    df_result["avg_export_price"] = np.where(
        df_result["total_exports_q"] > 0,
        df_result["total_exports_v"] / df_result["total_exports_q"],
        np.nan,
    )

    df_result["avg_import_price"] = np.where(
        df_result["total_imports_q"] > 0,
        df_result["total_imports_v"] / df_result["total_imports_q"],
        np.nan,
    )

    # ---------------------------------------------------------
    # STEP 7: Reorder Columns
    # ---------------------------------------------------------
    print(">>> 7. Reordering Columns...")

    cols_order = [
        "year",  # Year
        "region",  # Region
        "category",  # Product category
        "total_exports_q",  # Total quantity exported (tons)
        "total_exports_v",  # Total value exported (USD current)
        "total_imports_q",  # Total quantity imported (tons)
        "total_imports_v",  # Total value imported (USD current)
        "trade_balance_q",  # Trade balance (quantity)
        "trade_balance_v",  # Trade balance (value)
        "avg_export_price",  # Average export price
        "avg_import_price",  # Average import price
    ]

    df_result = df_result[cols_order]

    print(f"   Final columns: {list(df_result.columns)}")

    # ---------------------------------------------------------
    # STEP 8: Save Output
    # ---------------------------------------------------------
    print(">>> 8. Saving Region-Category Trade Totals...")

    out_file = defs.FINAL_OUTPUT / "A_3g_region_category_trade_totals.parquet"
    os.makedirs(defs.FINAL_OUTPUT, exist_ok=True)
    df_result.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"   Saved: {out_file}")
    print(f"   Rows: {len(df_result):,}")
    print(f"   File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")

    return out_file, df_result


if __name__ == "__main__":
    out_file, df_result = calculate_region_category_totals()

    # --- ANALYSIS OF RESULTS ---
    if df_result is None:
        print("\nError: Could not complete calculation. Check error messages above.")
    else:
        print("\n" + "=" * 80)
        print(">>> Analyzing Region-Category Trade Totals...")
        print("=" * 80)

        print("\n1. Shape and Columns:")
        print(f"   Rows: {len(df_result):,}")
        print(f"   Columns: {df_result.shape[1]}")

        print(f"\n2. Year range: {df_result['year'].min()} to {df_result['year'].max()}")

        print(f"\n3. Unique regions: {df_result['region'].nunique()}")
        print(f"   Regions: {sorted(df_result['region'].unique())}")

        print(f"\n4. Unique categories: {df_result['category'].nunique()}")
        print(f"   Categories: {sorted(df_result['category'].unique())}")

        print("\n5. Export Summary:")
        print(f"   Total export quantity: {df_result['total_exports_q'].sum():,.0f} tons")
        print(f"   Total export value: ${df_result['total_exports_v'].sum():,.0f}")
        print(f"   Average export price: ${df_result['avg_export_price'].mean():.2f}/ton")

        print("\n6. Import Summary:")
        print(f"   Total import quantity: {df_result['total_imports_q'].sum():,.0f} tons")
        print(f"   Total import value: ${df_result['total_imports_v'].sum():,.0f}")
        print(f"   Average import price: ${df_result['avg_import_price'].mean():.2f}/ton")

        print("\n7. Top 10 Exporters by Quantity (latest year):")
        latest_year = df_result["year"].max()
        top_exporters = df_result[df_result["year"] == latest_year].nlargest(10, "total_exports_q")
        for idx, row in top_exporters.iterrows():
            print(
                f"   {row['region']:>5} ({row['category']:>10}): {row['total_exports_q']:>12,.0f} tons"
            )

        print("\n8. Top 10 Importers by Quantity (latest year):")
        top_importers = df_result[df_result["year"] == latest_year].nlargest(10, "total_imports_q")
        for idx, row in top_importers.iterrows():
            print(
                f"   {row['region']:>5} ({row['category']:>10}): {row['total_imports_q']:>12,.0f} tons"
            )

        print("\n9. Trade Balance Examples (latest year, by value):")
        latest_balance = df_result[df_result["year"] == latest_year].copy()
        print("   Top exporters (positive balance):")
        top_balance = latest_balance.nlargest(5, "trade_balance_v")
        for idx, row in top_balance.iterrows():
            print(
                f"      {row['region']:>5} ({row['category']:>10}): ${row['trade_balance_v']:>15,.0f}"
            )

        print("\n10. Data Quality Check:")
        print(f"   Missing export quantities: {df_result['total_exports_q'].isna().sum()}")
        print(f"   Missing import quantities: {df_result['total_imports_q'].isna().sum()}")
        print(f"   Zero export records: {(df_result['total_exports_q'] == 0).sum()}")
        print(f"   Zero import records: {(df_result['total_imports_q'] == 0).sum()}")

        print("\n11. First 5 rows:")
        print(df_result.head())
