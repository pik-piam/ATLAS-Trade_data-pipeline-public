import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# --- PATH SETUP END ---

# Load config.yaml for transport parameters
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)


def drop_rows_without_quantity(df_trade):
    """Drop flows with a value but a missing or zero quantity (missing BACI q).

    Kept, they add value without tonnes to every category/chapter sum downstream and
    inflate unit values (v/q) in A_3f and the model. Returns a copy with a fresh
    RangeIndex -- categorize_steel_products_ws uses index labels as list positions.
    """
    has_q = df_trade["q"].notna() & (df_trade["q"] > 0)
    if has_q.all():
        return df_trade.reset_index(drop=True)
    total_v = df_trade["v"].sum()
    dropped_v = df_trade.loc[~has_q, "v"].sum()
    print(
        f"   Dropped {(~has_q).sum():,} rows with missing/zero quantity "
        f"({dropped_v / total_v if total_v else 0.0:.2%} of value)"
    )
    return df_trade[has_q].reset_index(drop=True)


def categorise_by_year_hs(input_file, output_file, year, hs_chapter):
    """
    Load and categorize bilateral trade with transport costs for a specific year and HS2 chapter.

    This is the parameterized version for modular execution (Snakemake workflow).

    Args:
        input_file: Path to merged bilateral trade + transport costs file (from A_3d)
        output_file: Path to save categorized trade data
        year: int - Trade year (1995-2024)
        hs_chapter: int - HS2 chapter code (26, 72, 73)

    Returns:
        Path to output parquet file
    """
    print(f">>> Categorizing Bilateral Trade (HS{hs_chapter}, Year {year})...")

    # ---------------------------------------------------------
    # STEP 1: Load Merged Trade + Transport Costs (from A_3d)
    # ---------------------------------------------------------
    print(f">>> 1. Loading Merged Trade with Transport Costs (HS{hs_chapter}, Y{year})...")

    trade_file = Path(input_file)
    if not trade_file.exists():
        print(f"Error: Merged trade file not found: {trade_file}")
        print("Please run A_3d_BACI_UNCTAD_merge_by_year_hs() first.")
        return None

    df_trade = pd.read_parquet(trade_file, engine="pyarrow")
    print(f"   Loaded {len(df_trade):,} rows from A_3d output")
    df_trade = drop_rows_without_quantity(df_trade)

    # ---------------------------------------------------------
    # STEP 2: Categorize Products Using WorldSteel Mappings
    # ---------------------------------------------------------
    print(f">>> 2. Categorizing Products (HS{hs_chapter}, Y{year})...")

    df_categorized = utils.categorize_steel_products_ws(df_trade, hs_col="k")
    print(f"   After categorization: {len(df_categorized):,} rows")
    print(f"   Unique categories: {sorted(df_categorized['category'].unique())}")

    # ---------------------------------------------------------
    # STEP 3: Extract HS4 from HS6 codes
    # ---------------------------------------------------------
    if "hs4" not in df_categorized.columns:
        df_categorized["hs4"] = (df_categorized["k"] // 100).astype(int)

    # ---------------------------------------------------------
    # STEP 4: Prepare Weighted Averages for Transport Costs and Tariffs
    # ---------------------------------------------------------
    print(">>> 4. Preparing Weighted Averages for Transport Costs and Tariffs...")

    # Get transport parameters from config.yaml (single source of truth)
    transport_params_config = CONFIG.get("transport_params", {})
    transport_params = list(transport_params_config.values())

    # Filter to only include columns that exist in the dataframe
    transport_params = [col for col in transport_params if col in df_categorized.columns]

    # Also include tariff_ad-valorem if it exists (from BACI data A_2c)
    if (
        "tariff_ad-valorem" in df_categorized.columns
        and "tariff_ad-valorem" not in transport_params
    ):
        transport_params.append("tariff_ad-valorem")
        print("   Including tariff_ad-valorem in weighted average calculation")

    print(f"   Weighted average parameters: {transport_params}")

    # Create weighted cost columns (including tariffs)
    for param in transport_params:
        df_categorized[f"Weighted_{param}"] = df_categorized[param] * df_categorized["v"]
        df_categorized[f"FOB_valid_{param}"] = df_categorized["v"].where(
            df_categorized[param].notna(), 0
        )

    # ---------------------------------------------------------
    # STEP 5: Aggregate by ISO3 Country Pair and Category
    # ---------------------------------------------------------
    print(f">>> 5. Aggregating by Country Pair and Category (HS{hs_chapter}, Y{year})...")

    # Include ALL region columns (exp_region*, imp_region* - both regular and ATLAS)
    region_cols = [
        c
        for c in df_categorized.columns
        if c.startswith("exp_region") or c.startswith("imp_region")
    ]
    group_cols = ["year", "exp_iso3", "imp_iso3", "category"] + region_cols

    # groupby(dropna=True) below (and in 5b/5c) would silently discard rows with a missing
    # region -- this is how BACI 490 (Taiwan, no ATLAS_CODE) once vanished from A_3e/A_3f.
    for col in region_cols:
        n_missing = df_categorized[col].isna().sum()
        if n_missing:
            iso3_col = "exp_iso3" if col.startswith("exp_") else "imp_iso3"
            missing_iso3 = sorted(
                df_categorized.loc[df_categorized[col].isna(), iso3_col].astype(str).unique()
            )
            raise ValueError(
                f"Column '{col}' is NaN in {n_missing:,} rows (HS{hs_chapter}, Y{year}); these "
                f"would be silently dropped by the aggregation. Check the region mapping "
                f"(A_1/A_1b) for: {missing_iso3}"
            )

    agg_dict = {
        "q": "sum",
        "v": "sum",
    }

    # Add weighted transport cost columns
    for param in transport_params:
        agg_dict[f"Weighted_{param}"] = "sum"
        agg_dict[f"FOB_valid_{param}"] = "sum"

    df_aggregated = df_categorized.groupby(group_cols, as_index=False).agg(agg_dict)

    # Calculate weighted averages for transport costs and tariffs
    # All parameters are calculated as: sum(param * v) / sum(v_where_valid)
    for param in transport_params:
        df_aggregated[param] = df_aggregated[f"Weighted_{param}"] / df_aggregated[
            f"FOB_valid_{param}"
        ].replace(0, np.nan)
        df_aggregated = df_aggregated.drop(columns=[f"Weighted_{param}", f"FOB_valid_{param}"])

    print(f"   Aggregated to {len(df_aggregated):,} rows")

    # ---------------------------------------------------------
    # STEP 5b: Create HS2 Chapter Level Aggregation (parallel track)
    # ---------------------------------------------------------
    print(f">>> 5b. Creating HS2 Chapter Level Aggregation (HS{hs_chapter})...")

    # Uncategorised flows (already without the quantity-less rows dropped in step 1)
    df_trade_hs = df_trade.copy()

    # Calculate HS4 from HS6
    df_trade_hs["hs4"] = (df_trade_hs["k"] // 100).astype(int)

    # Filter for rows where the first two digits of HS4 match the HS chapter
    # (e.g., HS4 72xx -> chapter 72)
    df_trade_hs_filtered = df_trade_hs[(df_trade_hs["hs4"] // 100) == hs_chapter].copy()

    print(f"   Found {len(df_trade_hs_filtered):,} rows for HS{hs_chapter} chapter")

    # Prepare weighted averages (same as WorldSteel categorization)
    for param in transport_params:
        df_trade_hs_filtered[f"Weighted_{param}"] = (
            df_trade_hs_filtered[param] * df_trade_hs_filtered["v"]
        )
        df_trade_hs_filtered[f"FOB_valid_{param}"] = df_trade_hs_filtered["v"].where(
            df_trade_hs_filtered[param].notna(), 0
        )

    # Aggregate at HS chapter level (same grouping as WorldSteel, but summing all codes in chapter)
    # Include ALL region columns (exp_region*, imp_region* - both regular and ATLAS)
    region_cols_hs = [
        c
        for c in df_trade_hs_filtered.columns
        if c.startswith("exp_region") or c.startswith("imp_region")
    ]
    group_cols_hs = ["year", "exp_iso3", "imp_iso3"] + region_cols_hs
    agg_dict_hs = {
        "q": "sum",
        "v": "sum",
    }

    for param in transport_params:
        agg_dict_hs[f"Weighted_{param}"] = "sum"
        agg_dict_hs[f"FOB_valid_{param}"] = "sum"

    df_aggregated_hs = df_trade_hs_filtered.groupby(group_cols_hs, as_index=False).agg(agg_dict_hs)

    # Calculate weighted averages (same formula: sum(param * v) / sum(v_where_valid))
    for param in transport_params:
        df_aggregated_hs[param] = df_aggregated_hs[f"Weighted_{param}"] / df_aggregated_hs[
            f"FOB_valid_{param}"
        ].replace(0, np.nan)
        df_aggregated_hs = df_aggregated_hs.drop(
            columns=[f"Weighted_{param}", f"FOB_valid_{param}"]
        )

    # Add category column with HS chapter label
    df_aggregated_hs["category"] = f"HS{hs_chapter}"

    print(f"   HS{hs_chapter} chapter aggregation: {len(df_aggregated_hs):,} rows")

    # ---------------------------------------------------------
    # STEP 5c: Create HS2 Chapter Core Aggregation (excluding specified categories)
    # ---------------------------------------------------------
    print(f">>> 5c. Creating HS2 Chapter Core Aggregation (HS{hs_chapter}_core)...")

    # Load config to get exclusion list and worldsteel_products mapping
    config_file = repo_root / "config.yaml"
    with open(config_file, "r") as f:
        config = yaml.safe_load(f)

    exclude_subkeys = config.get("a3e_hs_chapter_exclude_categories", [])
    worldsteel_products = config.get("worldsteel_products", {})

    if exclude_subkeys:
        print(f"   Excluding categories: {exclude_subkeys}")

        # Map subkeys to HS6 codes
        excluded_hs6_codes = set()
        for subkey in exclude_subkeys:
            if subkey in worldsteel_products:
                excluded_hs6_codes.update(worldsteel_products[subkey])
                print(f"     {subkey}: {len(worldsteel_products[subkey])} HS6 codes")

        print(f"   Total excluded HS6 codes: {len(excluded_hs6_codes)}")

        # Create core filtered dataset (exclude specified HS6 codes)
        df_trade_hs_filtered_core = df_trade_hs_filtered[
            ~df_trade_hs_filtered["k"].isin(excluded_hs6_codes)
        ].copy()

        print(
            f"   Core dataframe after exclusion: {len(df_trade_hs_filtered_core):,} rows "
            f"(from {len(df_trade_hs_filtered):,})"
        )

        # Prepare weighted averages for core data
        for param in transport_params:
            df_trade_hs_filtered_core[f"Weighted_{param}"] = (
                df_trade_hs_filtered_core[param] * df_trade_hs_filtered_core["v"]
            )
            df_trade_hs_filtered_core[f"FOB_valid_{param}"] = df_trade_hs_filtered_core["v"].where(
                df_trade_hs_filtered_core[param].notna(), 0
            )

        # Aggregate core data at HS chapter level
        df_aggregated_hs_core = df_trade_hs_filtered_core.groupby(
            group_cols_hs, as_index=False
        ).agg(agg_dict_hs)

        # Calculate weighted averages for core
        for param in transport_params:
            df_aggregated_hs_core[param] = df_aggregated_hs_core[
                f"Weighted_{param}"
            ] / df_aggregated_hs_core[f"FOB_valid_{param}"].replace(0, np.nan)
            df_aggregated_hs_core = df_aggregated_hs_core.drop(
                columns=[f"Weighted_{param}", f"FOB_valid_{param}"]
            )

        # Add category column for core aggregate
        df_aggregated_hs_core["category"] = f"HS{hs_chapter}_core"

        print(f"   HS{hs_chapter}_core chapter aggregation: {len(df_aggregated_hs_core):,} rows")

        # Combine: WorldSteel categories + Full HS chapter aggregate + Core HS chapter aggregate
        df_aggregated = pd.concat(
            [df_aggregated, df_aggregated_hs, df_aggregated_hs_core], ignore_index=True
        )

        print(
            f"   Combined: {len(df_aggregated):,} rows (WorldSteel categories + HS{hs_chapter} + HS{hs_chapter}_core)"
        )
    else:
        print("   No exclusion list configured, skipping core aggregation")
        # Combine: WorldSteel categories + Full HS chapter aggregate only
        df_aggregated = pd.concat([df_aggregated, df_aggregated_hs], ignore_index=True)

        print(
            f"   Combined: {len(df_aggregated):,} rows (WorldSteel categories + HS{hs_chapter} aggregation)"
        )

    # ---------------------------------------------------------
    # STEP 6: Clean and Finalize Columns
    # ---------------------------------------------------------
    print(">>> 6. Finalizing Columns...")

    # Base columns (always required)
    required_cols = ["year", "exp_iso3", "imp_iso3", "category", "q", "v", "FOB value (US$)"]

    # Include ALL region columns (exp_region*, imp_region* - both regular and ATLAS)
    region_cols = [
        c for c in df_aggregated.columns if c.startswith("exp_region") or c.startswith("imp_region")
    ]

    final_cols = required_cols + region_cols + transport_params
    final_cols = [col for col in final_cols if col in df_aggregated.columns]

    df_categorized_out = df_aggregated[final_cols].copy()

    # ---------------------------------------------------------
    # STEP 7: Save Categorized Data
    # ---------------------------------------------------------
    print(">>> 7. Saving Categorized Trade...")

    out_file = Path(output_file)
    os.makedirs(out_file.parent, exist_ok=True)
    df_categorized_out.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")

    print(f"    Saved: {out_file}")
    print(f"    File size: {os.path.getsize(out_file) / 1024**2:.1f} MB")
    print(f"    Rows: {len(df_categorized_out):,}")

    return out_file
