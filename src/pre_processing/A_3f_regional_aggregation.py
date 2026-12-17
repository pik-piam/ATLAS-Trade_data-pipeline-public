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

import config.definitions as defs
from src import utils

# --- PATH SETUP END ---

# Load config.yaml for transport parameters
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)


def get_region_columns(region_type):
    """
    Get the appropriate region column names based on region type.

    Reads column mappings from config.yaml (region_mappings section).

    Args:
        region_type (str): Region type identifier (e.g., "REMIND", "ATLAS")

    Returns:
        tuple: (exp_region_col, imp_region_col) column names

    Raises:
        ValueError: If region_type is not found in config or columns are missing
    """
    # Get region mappings from config.yaml
    region_mappings = CONFIG.get("region_mappings", {})

    if region_type not in region_mappings:
        available_types = list(region_mappings.keys())
        raise ValueError(
            f"Region type '{region_type}' not found in config.yaml region_mappings. "
            f"Available types: {available_types}"
        )

    mapping = region_mappings[region_type]

    # Validate that both columns are defined
    if "exp_column" not in mapping or "imp_column" not in mapping:
        raise ValueError(
            f"Region type '{region_type}' in config.yaml is missing "
            f"'exp_column' or 'imp_column' definition"
        )

    return mapping["exp_column"], mapping["imp_column"]


def aggregate_all_years_hs_to_regional(output_regional, output_regional_ext, region_type="REMIND"):
    """
    Combine all year/HS-specific categorized trade files and aggregate to regional level.

    This reads all 90 files (30 years × 3 HS chapters) from A_3e output and:
    1. Concatenates them
    2. Aggregates from iso3-pair level to regional-pair level
    3. Recalculates weighted averages for transport costs at regional level
    4. Saves combined result with regional grouping to two locations (local + external)

    Now parameterized to support multiple region types (REMIND, ATLAS, etc.)

    Args:
        output_regional: Path to save the regional aggregated trade data (local model_inputs)
        output_regional_ext: Path to save the regional aggregated trade data (external ATLAS-Trade)
        region_type: Region type identifier ("REMIND" or "ATLAS") to determine which region columns to use

    Returns:
        Tuple of (output_regional, output_regional_ext) paths
    """
    print(
        f">>> Combining All Year/HS Files and Aggregating to Regional Level (Region Type: {region_type})..."
    )

    # Get the appropriate region columns for this region type
    exp_region_col, imp_region_col = get_region_columns(region_type)
    print(f"   Using region columns: {exp_region_col}, {imp_region_col}")

    # ---------------------------------------------------------
    # STEP 1: Load All Year/HS-Specific Files
    # ---------------------------------------------------------
    print(">>> 1. Loading All Year/HS-Specific Categories Trade Files from A_3e...")

    all_dfs = []
    # HS chapters come from config.yaml (single source of truth), so plastics
    # chapters (39/40) are included alongside steel (26/72/73) without editing defs.
    hs_chapters = CONFIG.get("hs_chapters", defs.HS_CHAPTERS)
    for year in range(defs.START_YEAR, defs.END_YEAR + 1):
        for hs_chapter in hs_chapters:
            filename = (
                f"A_3e_categorised_bilateral_trade_and_transport_costs_iso3_"
                f"HS{hs_chapter}_Y{year}.parquet"
            )
            file_path = defs.OUTPUT_FOLDER / "A_3e_categorised_trade" / filename

            if file_path.exists():
                df = pd.read_parquet(file_path, engine="pyarrow")
                all_dfs.append(df)
                print(f"   Loaded HS{hs_chapter} Y{year}: {len(df):,} rows")
            else:
                print(f"   Missing: HS{hs_chapter} Y{year}")

    if not all_dfs:
        print("Error: No year/HS files found.")
        return None

    print(f">>> Combining {len(all_dfs)} files...")
    df_combined = pd.concat(all_dfs, ignore_index=True)
    print(f"   Total combined rows: {len(df_combined):,}")

    # ---------------------------------------------------------
    # STEP 2: Identify Transport Cost Parameters
    # ---------------------------------------------------------
    print(">>> 2. Identifying Transport Cost Parameters...")

    # Get transport parameters from config.yaml (single source of truth)
    transport_params_config = CONFIG.get("transport_params", {})
    transport_params = list(transport_params_config.values())

    # Filter to only include columns that exist in the dataframe
    transport_params = [col for col in transport_params if col in df_combined.columns]

    # Also include tariff_ad-valorem if it exists (from BACI data A_2c)
    if "tariff_ad-valorem" in df_combined.columns and "tariff_ad-valorem" not in transport_params:
        transport_params.append("tariff_ad-valorem")
        print("   Including tariff_ad-valorem in weighted average calculation")

    print(f"   Transport cost parameters: {transport_params}")

    # Determine which parameters to use for weighting
    # (exclude current non-constant versions if constant versions exist)
    params_for_weighting = transport_params.copy()

    # ---------------------------------------------------------
    # STEP 3: Prepare Weighted Averages
    # ---------------------------------------------------------
    print(">>> 3. Preparing Weighted Averages for Regional Aggregation...")

    # Use trade value 'v' as the weight (same approach as A_3e)
    for param in params_for_weighting:
        df_combined[f"Weighted_{param}"] = df_combined[param] * df_combined["v"]
        # Track which rows have valid data for this parameter
        df_combined[f"FOB_valid_{param}"] = df_combined["v"].where(df_combined[param].notna(), 0)

    # ---------------------------------------------------------
    # STEP 4: Aggregate to Regional Level
    # ---------------------------------------------------------
    print(
        f">>> 4. Aggregating from ISO3 Pairs to Regional Pairs (using {exp_region_col}, {imp_region_col})..."
    )

    # Verify that the required region columns exist
    if exp_region_col not in df_combined.columns:
        available_cols = [c for c in df_combined.columns if c.startswith("exp_region")]
        raise ValueError(
            f"Column '{exp_region_col}' not found. Available exp_region columns: {available_cols}"
        )

    if imp_region_col not in df_combined.columns:
        available_cols = [c for c in df_combined.columns if c.startswith("imp_region")]
        raise ValueError(
            f"Column '{imp_region_col}' not found. Available imp_region columns: {available_cols}"
        )

    # Guard against groupby(dropna=True) (the pandas default) silently discarding rows: if any
    # of the loaded year/HS files predate support for this region_type, exp_region_col/
    # imp_region_col will be NaN for those rows, and the groupby below would drop them without
    # any warning -- this is exactly how the ATLAS output once silently collapsed to one year.
    for col in (exp_region_col, imp_region_col):
        n_missing = df_combined[col].isna().sum()
        if n_missing:
            affected_years = sorted(df_combined.loc[df_combined[col].isna(), "year"].unique())
            raise ValueError(
                f"Column '{col}' is NaN in {n_missing:,} of {len(df_combined):,} combined rows "
                f"(years affected: {affected_years}). The groupby below would silently drop "
                f"these rows (pandas groupby default dropna=True). Likely cause: one or more "
                f"A_3e_categorised_trade files are stale and predate support for "
                f"region_type='{region_type}'. Regenerate the affected A_3e outputs before "
                f"re-running this aggregation."
            )

    agg_dict = {
        "q": "sum",  # Quantity
        "v": "sum",  # Trade value
    }

    for param in params_for_weighting:
        agg_dict[f"Weighted_{param}"] = "sum"
        agg_dict[f"FOB_valid_{param}"] = "sum"

    df_regional = df_combined.groupby(
        ["year", exp_region_col, imp_region_col, "category"], as_index=False
    ).agg(agg_dict)

    # Recalculate weighted averages at regional level
    # Formula: sum(param * weight) / sum(weight_where_valid)
    for param in params_for_weighting:
        df_regional[param] = df_regional[f"Weighted_{param}"] / df_regional[
            f"FOB_valid_{param}"
        ].replace(0, np.nan)
        df_regional = df_regional.drop(columns=[f"Weighted_{param}", f"FOB_valid_{param}"])

    print(f"   Aggregated to {len(df_regional):,} regional rows")

    # ---------------------------------------------------------
    # STEP 5: Calculate Reference Prices
    # ---------------------------------------------------------
    print(">>> 5. Calculating Reference Prices...")

    df_regional["ref_price"] = df_regional["v"] / df_regional["q"].replace(0, np.nan)

    # ---------------------------------------------------------
    # STEP 5b: Convert USD-Denominated Columns to EUR
    # ---------------------------------------------------------
    # A same-year nominal conversion via cet_units. Safe to do here (after aggregation, rather
    # than upstream on the raw per-year x HS-chapter files) because 'year' is a groupby key at
    # every aggregation step, so per-year scalar conversion commutes with the sums/weighted
    # averages above: converting post-aggregation gives identical results to converting the raw
    # inputs, at a fraction of the row count.
    print(">>> 5b. Converting USD-Denominated Columns to EUR...")

    eur_fallback_rates = CONFIG.get("currency_conversion_fallback", {}).get("usd_to_eur") or {}

    df_regional = utils.add_eur_column(
        df_regional, "year", "v", output_col="v_eur", fallback_rates=eur_fallback_rates
    )

    usd_transport_params = [p for p in transport_params if "US$" in p]
    eur_transport_params = []
    for param in usd_transport_params:
        eur_param = param.replace("US$", "EUR")
        df_regional = utils.add_eur_column(
            df_regional, "year", param, output_col=eur_param, fallback_rates=eur_fallback_rates
        )
        eur_transport_params.append(eur_param)

    # ---------------------------------------------------------
    # STEP 6: Save Combined Regional Output to Both Locations
    # ---------------------------------------------------------
    print(">>> 6. Saving Combined Regional Aggregated Trade...")

    # Reorder columns
    cols_order = [
        "year",
        exp_region_col,
        imp_region_col,
        "category",
        "q",
        "v",
        "v_eur",
        "ref_price",
    ]
    cols_order.extend(transport_params)
    cols_order.extend(eur_transport_params)
    cols_order = [col for col in cols_order if col in df_regional.columns]

    df_regional_final = df_regional[cols_order]

    # Save to local path
    out_file_regional = Path(output_regional)
    os.makedirs(out_file_regional.parent, exist_ok=True)
    df_regional_final.to_parquet(
        out_file_regional, index=False, compression="snappy", engine="pyarrow"
    )

    print(f"   Saved local: {out_file_regional}")
    print(f"   File size: {os.path.getsize(out_file_regional) / 1024**2:.1f} MB")
    print(f"   Rows: {len(df_regional_final):,}")
    print(f"   Columns: {len(df_regional_final.columns)}")

    # Save to external path (ATLAS-Trade directory)
    out_file_regional_ext = Path(output_regional_ext)
    os.makedirs(out_file_regional_ext.parent, exist_ok=True)
    df_regional_final.to_parquet(
        out_file_regional_ext, index=False, compression="snappy", engine="pyarrow"
    )

    print(f"   Saved external: {out_file_regional_ext}")

    return (out_file_regional, out_file_regional_ext)
