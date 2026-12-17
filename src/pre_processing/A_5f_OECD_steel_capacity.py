# ============================================================================
# A_5f: OECD steelmaking capacity (raw CSV -> ISO3)
# ============================================================================
"""
Process the OECD crude steelmaking capacity dataset (OECD.STI.SIP, dataflow
DSD_STEEL_CAPACITY@DF_CRUDE_STEEL, total equipment, annual, country level) into an ISO3-level
table with region codes.

Used by A_11e (country capacity reconciliation of the Steel-iq plant ladder) as one of the two
capacity references next to GEM (A_5e). The OECD series has no technology split, so it only
provides the ``combined`` technology.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Optional

import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils  # noqa: E402
from src.pre_processing.A_5_capacity_growth_utils import write_parquet  # noqa: E402

# --- PATH SETUP END ---

MEASURE = "CRUDE_STEEL_CAP"
EQUIPMENT_TOTAL = "_T"
TECHNOLOGY = "combined"
REQUIRED_COLUMNS = ["REF_AREA", "TIME_PERIOD", "OBS_VALUE", "MEASURE", "EQUIPMENT", "UNIT_MULT"]


def read_oecd_capacity(oecd_file: str | Path) -> pd.DataFrame:
    """Country-level OECD capacity in Mt: columns iso3, Year, capacity_mt."""
    raw = pd.read_csv(oecd_file)
    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"OECD capacity file is missing columns {missing}")
    df = raw[(raw["MEASURE"] == MEASURE) & (raw["EQUIPMENT"] == EQUIPMENT_TOTAL)].copy()
    if df.empty:
        raise ValueError(f"No rows with MEASURE={MEASURE} and EQUIPMENT={EQUIPMENT_TOTAL}")
    df = df.dropna(subset=["OBS_VALUE"])
    df["capacity_mt"] = df["OBS_VALUE"].astype(float) * 10.0 ** df["UNIT_MULT"].astype(int) / 1e6
    df = df.rename(columns={"REF_AREA": "iso3", "TIME_PERIOD": "Year"})
    df["Year"] = df["Year"].astype(int)
    return df.groupby(["iso3", "Year"], as_index=False)["capacity_mt"].sum()


def attach_regions(df: pd.DataFrame, region_map_file: str | Path) -> pd.DataFrame:
    """Add RegionCode / ATLAS_CODE (and any configured extra region columns) per ISO3."""
    region_df = utils.load_and_clean_region_map(region_map_file)
    extra = list(utils.get_config().get("additional_region_columns", {}).keys())
    cols = ["iso3", "RegionCode"] + [c for c in extra if c in region_df.columns]
    mapping = region_df[cols].drop_duplicates(subset=["iso3"])
    out = df.merge(mapping, on="iso3", how="left")
    unmatched = sorted(out.loc[out["RegionCode"].isna(), "iso3"].unique())
    if unmatched:
        raise ValueError(f"OECD countries without a region mapping: {unmatched}")
    return out


def process_oecd_capacity_iso3(
    oecd_file: str, region_map_file: str, output_iso3: str, verbose: bool = True
) -> Optional[str]:
    """Raw OECD CSV -> ISO3-level parquet with region codes."""
    try:
        if verbose:
            print(">>> OECD steelmaking capacity (ISO3 level)")
            print(f"    OECD file: {oecd_file}")
        df = attach_regions(read_oecd_capacity(oecd_file), region_map_file)
        df["technology"] = TECHNOLOGY
        df = df.sort_values(["iso3", "Year"]).reset_index(drop=True)
        if verbose:
            print(
                f"    {df['iso3'].nunique()} countries, {df['Year'].min()}-{df['Year'].max()}, "
                f"world {df.groupby('Year')['capacity_mt'].sum().iloc[-1]:.0f} Mt in the last year"
            )
        write_parquet(df, output_iso3)
        if verbose:
            print(f"    Saved: {output_iso3}")
        return str(output_iso3)
    except Exception as e:
        print(f"    Error processing OECD capacity: {e}")
        traceback.print_exc()
        return None
