import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np

# python.exe -c "import sys; from cet_units_generate.cli import generate; \
#   sys.argv=['units-generate', r'.venv/tmp_units_generated']; generate()"


# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils
from config import definitions as defs

# --- PATH SETUP END ---


def process_unctad_aggregation():
    print(">>> 1. Loading Filtered Data from Parquet (A_3b_UNCTAD_filtering_steel.py)...")

    # Load the parquet file created by A_3b_UNCTAD_filtering_steel.py
    parquet_file = defs.OUTPUT_FOLDER / "A_3b_UNCTAD_steel_transport_costs_filtered_iso3.parquet"

    if not parquet_file.exists():
        print(f"Error: Parquet file not found: {parquet_file}")
        print("Please run A_3b_UNCTAD_filtering_steel.py first.")
        return

    df_all = pd.read_parquet(parquet_file, engine="pyarrow")
    print(f"    Loaded {len(df_all):,} rows from {parquet_file}")
    print(f"    Columns: {list(df_all.columns)}")

    # Columns should already be renamed from A_3b_UNCTAD_filtering_steel.py
    # but ensure they match expected names
    df_all = df_all.rename(
        columns={
            "Year": "year",
            "Origin_ISO3": "exp_iso3",
            "Origin_Region": "exp_region",
            "Destination_ISO3": "imp_iso3",
            "Destination_Region": "imp_region",
            "HS4": "hs4",
        },
        errors="ignore",
    )

    # Get transport cost parameter names
    transport_cost_param = defs.UNCTAD_TRANSPORT_COST_PARAM
    transport_cost_param_backup = defs.UNCTAD_TRANSPORT_COST_PARAM_BACKUP

    # Pre-calculation for weighted averages: Cost_Param * FOB value
    df_all["Weighted_Primary"] = df_all[transport_cost_param] * df_all["FOB value (US$)"]
    df_all["Weighted_Backup"] = df_all[transport_cost_param_backup] * df_all["FOB value (US$)"]

    print(">>> 2. Calculating Weighted Averages (Yearly by HS4)...")

    grouped = df_all.groupby(["hs4", "year", "exp_region", "imp_region"], as_index=False).agg(
        Weighted_Primary_Sum=("Weighted_Primary", "sum"),
        Weighted_Backup_Sum=("Weighted_Backup", "sum"),
        Total_FOB=("FOB value (US$)", "sum"),
    )

    # Calculate Rates
    grouped["Weighted_Cost_Rate"] = grouped["Weighted_Primary_Sum"] / grouped["Total_FOB"]
    grouped["Weighted_Backup_Rate"] = grouped["Weighted_Backup_Sum"] / grouped["Total_FOB"]

    # Clean up intermediate columns
    grouped = grouped.drop(columns=["Weighted_Primary_Sum", "Weighted_Backup_Sum"])

    # Rename hs4 to category for compatibility with downstream processing
    grouped = grouped.rename(columns={"hs4": "category"})

    print(f">>> 3. Converting to Constant USD ({defs.USD_CONSTANT_YEAR}) using Utils...")

    # We need to convert the Rates and the FOB values
    # Using utils.add_constant_usd_column

    # Note: Primary Cost Rate (Ad-valorem) is percentage-based, no const USD needed

    # 1. Convert Backup Cost Rate
    grouped = utils.add_constant_usd_column(
        grouped, "year", "Weighted_Backup_Rate", defs.USD_CONSTANT_YEAR
    )

    # 3. Convert Total FOB
    grouped = utils.add_constant_usd_column(grouped, "year", "Total_FOB", defs.USD_CONSTANT_YEAR)

    # Ensure we have cost-sum columns for yearly rows
    const_backup_rate_col = f"Weighted_Backup_Rate_CONST_{defs.USD_CONSTANT_YEAR}"
    const_fob_col = f"Total_FOB_CONST_{defs.USD_CONSTANT_YEAR}"

    grouped["Cost_Sum_Backup_Current"] = grouped["Weighted_Backup_Rate"] * grouped["Total_FOB"]

    if const_backup_rate_col in grouped.columns and const_fob_col in grouped.columns:
        grouped["Cost_Sum_Backup_Const"] = grouped[const_backup_rate_col] * grouped[const_fob_col]
    else:
        grouped["Cost_Sum_Backup_Const"] = np.nan

    print(">>> 4. Finalizing Year-by-Year Aggregation...")

    # Keep only year-by-year aggregation (no multi-year average rows)
    grouped["year"] = grouped["year"].astype(int)
    final_df = grouped.copy()

    # Rename category column (regions already named correctly from groupby)
    final_df = final_df.rename(columns={"category": "hs4"})

    # Select only required output columns
    # Primary (Ad-valorem) is percentage, no const USD needed
    # Backup (Per-unit) needs both current and constant USD
    const_backup_rate_col = f"Weighted_Backup_Rate_CONST_{defs.USD_CONSTANT_YEAR}"
    output_cols = [
        "hs4",
        "exp_region",
        "imp_region",
        "year",
        "Weighted_Cost_Rate",
        "Weighted_Backup_Rate",
        const_backup_rate_col,
    ]
    final_df = final_df[output_cols].copy()

    # Generate output column names using truncated parameter names
    primary_name = transport_cost_param
    backup_name = transport_cost_param_backup
    const_backup_name = f"{backup_name}_CONST_{defs.USD_CONSTANT_YEAR}"

    # Standardize column names for output
    final_df = final_df.rename(
        columns={
            "Weighted_Cost_Rate": primary_name,
            "Weighted_Backup_Rate": backup_name,
            const_backup_rate_col: const_backup_name,
        }
    )

    print("\n>>> 6. Expanding Years Using TRANSPORT_YEAR_MAPPING...")

    # Expand years based on TRANSPORT_YEAR_MAPPING from definitions
    df_expanded = [final_df.copy()]

    print(f"   TRANSPORT_YEAR_MAPPING: {defs.TRANSPORT_YEAR_MAPPING}")

    for baci_year, transport_year in defs.TRANSPORT_YEAR_MAPPING.items():
        # Check if we have transport data for the source year
        if transport_year in final_df["year"].values:
            # Get data for that year and assign the BACI year to it
            df_source = final_df[final_df["year"] == transport_year].copy()
            df_source["year"] = baci_year
            # For mapped years, keep current-USD per-unit values empty and
            # preserve constant-USD values in their dedicated column.
            if backup_name in df_source.columns:
                df_source[backup_name] = np.nan
            df_expanded.append(df_source)
            print(
                f"   Expanded {transport_year} transport data -> {baci_year} ({len(df_source):,} rows)"
            )
        else:
            print(
                f"   Warning: No transport data for year {transport_year} (needed for {baci_year})"
            )

    final_df = pd.concat(df_expanded, ignore_index=True)
    print(f"   Expanded final aggregation: {len(final_df):,} rows")

    # Recompute current-USD backup rate only for rows where it is missing
    # (mapped years), preserving original observed current-USD values.
    if const_backup_name in final_df.columns:
        df_recomputed = utils.add_current_usd_column_from_constant(
            final_df[["year", const_backup_name]].copy(),
            year_col="year",
            value_col_const=const_backup_name,
            constant_year=defs.USD_CONSTANT_YEAR,
            output_col="_backup_recomputed",
        )

        if backup_name in final_df.columns:
            final_df[backup_name] = final_df[backup_name].fillna(
                df_recomputed["_backup_recomputed"]
            )
        else:
            final_df[backup_name] = df_recomputed["_backup_recomputed"]

    # Debug preview: inspect mapped-year rows to verify copy/recompute behavior.
    mapped_years = list(defs.TRANSPORT_YEAR_MAPPING.keys())
    mapped_rows = final_df[final_df["year"].isin(mapped_years)]
    if not mapped_rows.empty:
        debug_cols = [
            "year",
            "hs4",
            "exp_region",
            "imp_region",
            primary_name,
            backup_name,
            const_backup_name,
        ]
        debug_cols = [c for c in debug_cols if c in mapped_rows.columns]
        print("\n>>> Debug check: Sample mapped-year rows after backfilling...")
        print(mapped_rows[debug_cols].head(12).to_string(index=False))
    else:
        print("\n>>> Debug check: No mapped-year rows present to preview.")

    print("\n>>> 7. Saving Final Regional Aggregation...")

    out_file = defs.OUTPUT_FOLDER / "A_3c_UNCTAD_regional_transport_costs_steel.parquet"
    os.makedirs(defs.OUTPUT_FOLDER, exist_ok=True)
    final_df.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"Done. Saved to: {out_file}")
    print(f"Rows: {len(final_df)}")
    print(f"Columns: {list(final_df.columns)}")


def aggregate_unctad_by_year_hs(input_parquet, output_parquet, year, hs_chapter):
    """
    Load and aggregate UNCTAD transport costs to regional level for a specific year and HS2 chapter.

    This is the parameterized version for modular execution (Snakemake workflow).

    Args:
        input_parquet: str - Path to A_3b filtered parquet file
        output_parquet: str - Path to output parquet file
        year: int - Transport year (2016-2021)
        hs_chapter: int - HS2 chapter code (26, 72, 73)

    Returns:
        Path to output parquet file: A_3c_UNCTAD_regional_transport_costs_steel_HS{hs}_Y{year}.parquet
    """
    print(f">>> Aggregating Transport Costs to Regional Level (HS{hs_chapter}, Year {year})...")

    # Load year/HS-specific filtered data from A_3b output
    parquet_file = Path(input_parquet)

    if not parquet_file.exists():
        print(f"Error: Parquet file not found: {parquet_file}")
        print("Please run A_3b_UNCTAD_filtering_steel_by_year_hs() first.")
        return None

    df_all = pd.read_parquet(parquet_file, engine="pyarrow")
    print(f"    Loaded {len(df_all):,} rows from A_3b output")

    # Ensure columns are renamed correctly
    df_all = df_all.rename(
        columns={
            "Year": "year",
            "Origin_ISO3": "exp_iso3",
            "Origin_Region": "exp_region",
            "Destination_ISO3": "imp_iso3",
            "Destination_Region": "imp_region",
            "HS4": "hs4",
        },
        errors="ignore",
    )

    # Get transport cost parameter names
    transport_cost_param = defs.UNCTAD_TRANSPORT_COST_PARAM
    transport_cost_param_backup = defs.UNCTAD_TRANSPORT_COST_PARAM_BACKUP

    # Pre-calculation for weighted averages
    df_all["Weighted_Primary"] = df_all[transport_cost_param] * df_all["FOB value (US$)"]
    df_all["Weighted_Backup"] = df_all[transport_cost_param_backup] * df_all["FOB value (US$)"]

    print(f">>> Calculating Weighted Averages for HS{hs_chapter}, Year {year}...")

    # Group by regional level (regional trade routes)
    grouped = df_all.groupby(["hs4", "year", "exp_region", "imp_region"], as_index=False).agg(
        Weighted_Primary_Sum=("Weighted_Primary", "sum"),
        Weighted_Backup_Sum=("Weighted_Backup", "sum"),
        Total_FOB=("FOB value (US$)", "sum"),
    )

    # Calculate weighted rates
    grouped["Weighted_Cost_Rate"] = grouped["Weighted_Primary_Sum"] / grouped["Total_FOB"]
    grouped["Weighted_Backup_Rate"] = grouped["Weighted_Backup_Sum"] / grouped["Total_FOB"]

    # Clean up intermediate columns
    grouped = grouped.drop(columns=["Weighted_Primary_Sum", "Weighted_Backup_Sum"])

    # Rename for compatibility
    grouped = grouped.rename(columns={"hs4": "category"})

    print(f">>> Converting to Constant USD ({defs.USD_CONSTANT_YEAR})...")

    # NOTE: the resulting "..._CONST_2017" column (Weighted_Backup_Rate_CONST_2017, later renamed
    # to "Per-unit freight rate (US$/kg)_CONST_2017") is a dead end downstream: A_3d's
    # backfill_transport_costs() only backfills the ad-valorem parameter names, and A_3e's
    # config.yaml transport_params whitelist doesn't include it either, so it never reaches A_3f
    # or any data/model_inputs/ deliverable (see matching note in
    # A_3d__BACI_transport_merge_processing.py). If this column is ever picked back up
    # downstream, add a matching EUR_CONST_2017 counterpart using a FIXED 2017 USD->EUR rate
    # (e.g. Q("USD_2017").to("EUR_2017")) -- NOT utils.add_eur_column(), which converts each row
    # using that row's own year and would silently break the "constant 2017" property.

    # Convert Backup Cost Rate to constant USD
    grouped = utils.add_constant_usd_column(
        grouped, "year", "Weighted_Backup_Rate", defs.USD_CONSTANT_YEAR
    )

    # Convert Total FOB to constant USD
    grouped = utils.add_constant_usd_column(grouped, "year", "Total_FOB", defs.USD_CONSTANT_YEAR)

    # Finalize aggregation
    final_df = grouped.copy()
    final_df = final_df.rename(columns={"category": "hs4"})

    # Select required output columns
    const_backup_rate_col = f"Weighted_Backup_Rate_CONST_{defs.USD_CONSTANT_YEAR}"
    output_cols = [
        "hs4",
        "exp_region",
        "imp_region",
        "year",
        "Weighted_Cost_Rate",
        "Weighted_Backup_Rate",
        const_backup_rate_col,
    ]
    final_df = final_df[output_cols].copy()

    # Rename columns to parameter names
    backup_name = transport_cost_param_backup
    const_backup_name = f"{backup_name}_CONST_{defs.USD_CONSTANT_YEAR}"

    final_df = final_df.rename(
        columns={
            "Weighted_Cost_Rate": transport_cost_param,
            "Weighted_Backup_Rate": backup_name,
            const_backup_rate_col: const_backup_name,
        }
    )

    # Handle year mapping if needed
    print(f">>> Applying Year Mapping for HS{hs_chapter}, Year {year}...")
    df_expanded = [final_df.copy()]

    for baci_year, transport_year in defs.TRANSPORT_YEAR_MAPPING.items():
        if baci_year == year and transport_year in final_df["year"].values:
            df_source = final_df[final_df["year"] == transport_year].copy()
            df_source["year"] = baci_year
            if backup_name in df_source.columns:
                df_source[backup_name] = np.nan
            df_expanded.append(df_source)
            print(f"   Mapped {transport_year} -> {baci_year}")

    if len(df_expanded) > 1:
        final_df = pd.concat(df_expanded, ignore_index=True)

    print(f">>> Saving Regional Aggregation for HS{hs_chapter}, Year {year}...")

    out_file = Path(output_parquet)
    os.makedirs(out_file.parent, exist_ok=True)
    final_df.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"    Saved: {out_file}")
    print(f"    File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"    Rows: {len(final_df):,}")

    return out_file


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(
            "Usage: python A_3c_UNCTAD_aggregation.py <input_parquet> <output_parquet> <year> <hs_chapter>"
        )
        print("  input_parquet: Path to A_3b filtered parquet file")
        print("  output_parquet: Path to output parquet file")
        print("  year: Transport year (2016-2021)")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        sys.exit(1)

    input_parquet = sys.argv[1]
    output_parquet = sys.argv[2]
    year = int(sys.argv[3])
    hs_chapter = int(sys.argv[4])

    aggregate_unctad_by_year_hs(input_parquet, output_parquet, year, hs_chapter)
