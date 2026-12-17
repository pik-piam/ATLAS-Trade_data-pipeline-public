# ============================================================================
# A_6d: REMIND-MFA available scrap
# ============================================================================
"""
Aggregate the REMIND-MFA steel scrap-pool outputs into available scrap for steelmaking.

In REMIND-MFA, recovered end-of-life (EOL) scrap enters the scrap_market, where
scrap is traded; the scrap_market then feeds the scrap_pool, which also receives
new scrap from forming and manufacturing. The scrap_pool is split into
steel_production_scrap_based (all scrap used in steelmaking; no BOF/EAF split)
and excess_scrap (not used in further production).

Inputs (REMIND_MFA/steel, ISO3 or REMIND-H12 region x Time, value in t):
  - scrap_pool__steel_production_scrap_based.csv  (scrap used in steel production)
  - scrap_pool__excess_scrap.csv                  (scrap NOT used in further production)

Available scrap (value_mt) is steel_production_scrap_based only; excess scrap is
kept as a separate column. Values are converted t -> Mt and aggregated to every
configured region type (REMIND via RegionCode, ATLAS via ATLAS_CODE),
mirroring the A_6 / A_6b fabrication logic.

Comparison-only columns (NOT part of value_mt): excess_scrap_mt and the EOL scrap flows:
  - eol_management__scrap_market.csv (recovered EOL scrap before scrap trade, per End Use)
                                      -> eol_scrap_pre_trade_mt + eol_scrap_pre_trade_<end_use>_mt
  - scrap_market__scrap_pool.csv     (EOL scrap after scrap trade, entering the scrap pool)
                                      -> eol_scrap_post_trade_mt
Both sum to the same world total per year; per country they differ by scrap trade.

Outputs (one parquet per level):
  - iso3:        Time, Region (ISO3), region, region_atlas, <component>_mt..., value_mt
  - region type: Time, region, <component>_mt..., value_mt
value_mt is the available scrap used in steelmaking in Mt.
With region_resolution 'H12' (steel_mfa.region_resolution) the inputs are already at
REMIND region resolution: the regions are only checked against the REMIND regions
of the region mapping, and only the REMIND table is written (no ISO3 or ATLAS table).
The region-type tables (not the ISO3 table) are optionally also written to the
sibling ATLAS-Trade repo (data/model_inputs).
"""

import sys
from pathlib import Path
from typing import Dict, Optional

import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# --- PATH SETUP END ---

# Component name -> raw CSV file name (inside REMIND_MFA/steel); summed into value_mt
SCRAP_COMPONENTS = {
    "steel_production_scrap_based": "scrap_pool__steel_production_scrap_based.csv",
}

# Comparison-only flows (not summed into value_mt)
COMPARISON_COMPONENTS = {
    "excess_scrap": "scrap_pool__excess_scrap.csv",
    "eol_scrap_pre_trade": "eol_management__scrap_market.csv",
    "eol_scrap_post_trade": "scrap_market__scrap_pool.csv",
}

# Optional per-good dimension column ("Good" in older REMIND-MFA versions)
DIM_COLUMNS = ("End Use", "Good")

# Region type -> region column in the ISO3-level table (same convention as A_6b)
REGION_COLUMNS = {"REMIND": "region", "ATLAS": "region_atlas"}


def load_scrap_components(input_files: Dict[str, str], verbose: bool = True) -> pd.DataFrame:
    """
    Load the REMIND-MFA CSVs and combine them into one wide ISO3-level table.

    Files with an 'End Use' column (eol_management__scrap_market) are summed over
    end uses into <component>_mt and additionally kept per end use as
    <component>_<end_use>_mt.

    Args:
        input_files: component name -> CSV path (Time, Region, [End Use,] value [t])
        verbose: Print progress messages

    Returns:
        DataFrame with Time, Region, one <component>_mt column per input and
        value_mt (sum of the SCRAP_COMPONENTS only), all in Mt.
    """
    merged = None
    for component, path in input_files.items():
        df = pd.read_csv(path)
        missing = {"Time", "Region", "value"} - set(df.columns)
        if missing:
            raise KeyError(f"{path} is missing columns: {sorted(missing)}")

        df["Region"] = df["Region"].astype(str).str.strip().str.upper()
        dim_col = next((c for c in DIM_COLUMNS if c in df.columns), None)
        key = ["Time", "Region"] + ([dim_col] if dim_col else [])
        dupes = df.duplicated(subset=key).sum()
        if dupes:
            raise ValueError(f"{path} has {dupes} duplicate {tuple(key)} rows")

        if dim_col:
            by_good = df.pivot_table(
                index=["Time", "Region"], columns=dim_col, values="value", aggfunc="sum"
            )
            by_good.columns = [
                f"{component}_{str(g).lower().replace(' ', '_')}_mt" for g in by_good.columns
            ]
            by_good = by_good / 1e6  # t -> Mt
            df = df.groupby(["Time", "Region"], as_index=False)["value"].sum()

        if verbose:
            n_neg = int((df["value"] < 0).sum())
            print(
                f"    {component}: {len(df):,} rows, {df['Region'].nunique()} regions, "
                f"{df['Time'].min()}-{df['Time'].max()}, "
                f"missing={int(df['value'].isna().sum())}, negative={n_neg}"
                + (f" (min {df['value'].min():.3g} t)" if n_neg else "")
            )

        col = f"{component}_mt"
        df = df[["Time", "Region", "value"]].rename(columns={"value": col})
        df[col] = df[col] / 1e6  # t -> Mt
        if dim_col:
            df = df.merge(by_good.reset_index(), on=["Time", "Region"], how="left")

        if merged is None:
            merged = df
        else:
            merged = merged.merge(df, on=["Time", "Region"], how="outer", indicator=True)
            unmatched = (merged["_merge"] != "both").sum()
            if unmatched and verbose:
                print(
                    f"    Warning: {unmatched} (Time, Region) keys not in every file; filled with 0"
                )
            merged = merged.drop(columns="_merge")

    value_cols = [c for c in merged.columns if c.endswith("_mt")]
    merged[value_cols] = merged[value_cols].fillna(0.0)
    scrap_cols = [f"{c}_mt" for c in input_files if c in SCRAP_COMPONENTS]
    merged["value_mt"] = merged[scrap_cols].sum(axis=1)
    return merged.sort_values(["Time", "Region"]).reset_index(drop=True)


def add_region_columns(
    df: pd.DataFrame, region_map: str, region_col: str = "RegionCode"
) -> pd.DataFrame:
    """Attach REMIND ('region') and additional (e.g. 'region_atlas') region columns via ISO3."""
    df_regions = utils.load_and_clean_region_map(region_map)
    df_regions["iso3"] = df_regions["iso3"].astype(str).str.strip().str.upper()

    additional_region_columns = utils.get_config().get("additional_region_columns", {})
    additional_src_cols = [c for c in additional_region_columns if c in df_regions.columns]

    df_regions = (
        df_regions[["iso3", region_col] + additional_src_cols]
        .drop_duplicates(subset=["iso3"])
        .rename(columns={"iso3": "Region", region_col: "region"})
        .rename(columns={c: f"region_{additional_region_columns[c]}" for c in additional_src_cols})
    )
    return df.merge(df_regions, on="Region", how="left")


def aggregate_to_region_type(df_iso3: pd.DataFrame, region_type: str) -> pd.DataFrame:
    """Sum all *_mt columns by (Time, region column) for one region type."""
    region_col = REGION_COLUMNS.get(region_type, "region")
    if region_col not in df_iso3.columns:
        raise ValueError(f"Region column '{region_col}' for {region_type} not in ISO3 table")
    value_cols = [c for c in df_iso3.columns if c.endswith("_mt")]
    return (
        df_iso3.dropna(subset=[region_col])
        .groupby(["Time", region_col], as_index=False)[value_cols]
        .sum()
        .rename(columns={region_col: "region"})
    )


def process_available_scrap(
    input_files: Dict[str, str],
    region_map: str,
    output_iso3: Optional[str],
    output_regional: Dict[str, str],
    output_regional_ext: Optional[Dict[str, str]] = None,
    region_col: str = "RegionCode",
    region_resolution: str = "iso3",
    verbose: bool = True,
) -> Optional[str]:
    """
    Build the ISO3-level and regional available-scrap parquets.

    Args:
        input_files: component name -> scrap-market CSV path
        region_map: Path to the combined REMIND/ATLAS ISO3 region mapping CSV. With
            region_resolution 'H12' it is only used to check that the input regions
            are REMIND regions of region_col.
        output_iso3: Path to the ISO3-level output parquet (None with 'H12')
        output_regional: region type (e.g. "REMIND", "ATLAS") -> output parquet path
            (only "REMIND" with 'H12')
        output_regional_ext: optional region type -> copy path (e.g. in ../ATLAS-Trade-public/data/model_inputs)
        region_col: Mapping column for the REMIND region (default "RegionCode")
        region_resolution: Region resolution of the MFA data, "iso3" or "H12"
        verbose: Print progress messages

    Returns:
        Path to the ISO3-level output (REMIND output with 'H12') if successful, None otherwise
    """
    for path in input_files.values():
        if not Path(path).exists():
            if verbose:
                print(f"Error: scrap-market file not found: {path}")
            return None

    if verbose:
        print(">>> Processing REMIND-MFA available scrap (A_6d)")

    try:
        if region_resolution not in ("iso3", "H12"):
            raise ValueError(
                f"region_resolution must be 'iso3' or 'H12', got '{region_resolution}'"
            )

        df = load_scrap_components(input_files, verbose=verbose)

        if region_resolution == "H12":
            # MFA data is already at REMIND region resolution
            not_remind = sorted(set(output_regional) - {"REMIND"})
            if not_remind or output_iso3:
                raise ValueError(
                    "region_resolution 'H12' only supports the REMIND table; got outputs for "
                    f"{not_remind + (['iso3'] if output_iso3 else [])}"
                )
            utils.validate_remind_regions(
                df["Region"], region_map, region_col, label="REMIND-MFA scrap"
            )
            df["region"] = df["Region"]
        else:
            df = add_region_columns(df, region_map, region_col=region_col)

            unmapped = df[df["region"].isna()]
            # H12 data partly passes the ISO3 mapping (IND, JPN, USA are ISO3 codes too),
            # so fail when most regions are unmapped rather than only when all are
            if unmapped["Region"].nunique() > df["Region"].nunique() / 2:
                raise ValueError(
                    f"{unmapped['Region'].nunique()} of {df['Region'].nunique()} REMIND-MFA scrap "
                    f"regions are not ISO3 codes of the region mapping "
                    f"({sorted(unmapped['Region'].unique())[:20]}). The data looks like it is at "
                    "REMIND-H12 resolution; set steel_mfa.region_resolution: H12 or use ISO3 MFA data."
                )
            if len(unmapped):
                print(
                    f"    Warning: {unmapped['Region'].nunique()} ISO3 codes without a region "
                    f"(dropped in regional aggregation, {unmapped['value_mt'].sum():.3f} Mt over all years): "
                    f"{sorted(unmapped['Region'].unique())}"
                )

        if output_iso3:
            Path(output_iso3).parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(output_iso3, index=False, compression="snappy", engine="pyarrow")
            if verbose:
                print(f"    Saved ISO3 table: {output_iso3} ({len(df):,} rows)")

        for region_type, out_path in output_regional.items():
            df_reg = aggregate_to_region_type(df, region_type)
            out_paths = [out_path]
            if output_regional_ext and region_type in output_regional_ext:
                out_paths.append(output_regional_ext[region_type])
            for path in out_paths:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                df_reg.to_parquet(path, index=False, compression="snappy", engine="pyarrow")
                if verbose:
                    print(
                        f"    Saved {region_type} table: {path} "
                        f"({len(df_reg):,} rows, {df_reg['region'].nunique()} regions)"
                    )

        if verbose:
            for year in (2020, 2050, 2100):
                year_df = df[df["Time"] == year]
                line = f"    World {year}: available scrap {year_df['value_mt'].sum():,.1f} Mt"
                for col in ("excess_scrap_mt", "eol_scrap_pre_trade_mt", "eol_scrap_post_trade_mt"):
                    if col in year_df.columns:
                        line += f", {col} {year_df[col].sum():,.1f} Mt"
                print(line)

        return str(output_iso3 or next(iter(output_regional.values())))

    except Exception as e:
        if verbose:
            print(f"    Error processing available scrap: {e}")
            import traceback

            traceback.print_exc()
        return None
