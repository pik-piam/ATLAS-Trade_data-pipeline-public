# ============================================================================
# A_5b: ATLAS Regional Aggregation
# ============================================================================
"""
Downscale REMIND regional steel production (A_5b REMIND) to ATLAS regions
using ISO3-level MFA fabrication-demand shares (A_6) as weights.

Method, computed per ISO3 country against its TRUE REMIND region (from A_6's
'region'/'region_atlas' columns, which already reflect the authoritative
many-to-many ISO3<->region crosswalk):

    weight_i = mfa_value_mt(i) / sum(mfa_value_mt(j) for all j sharing i's
               REMIND region, same year)

    for every absolute production/demand column X in the A_5b REMIND table
    (raw_steel_demand_mt, BF_BOF, BF_BOF_CCS, DRI_H2_EAF, DRI_NG_EAF,
    DRI_NG_EAF_CCS, SCRAP_EAF, Total_DRI_Steel, Total_BF_BOF_Steel,
    non_dri_steel_demand_mt):

        iso3_X = weight_i * remind_region.X

These ISO3-level quantities are summed by ATLAS region, and DRI_Share/
SCRAP_Share/BF_BOF_Share/DRI_plus_BF_BOF_Share are recomputed from the
resulting ATLAS-level tonnage (the same way A_5a derives them from REMIND
tonnage) rather than copied from anywhere.

Per-ISO3 weighting (rather than one ATLAS-region-total / one REMIND-region-
total ratio) is required because 4 of 27 ATLAS regions straddle two REMIND
regions (e.g. NEU is majority UK, which is REMIND-EUR; OZE is majority
Australia/NZ, which is REMIND-CAZ, plus REMIND-OAS Pacific islands) --
per-ISO3 weighting handles these correctly with no special-casing.

This module replaces the previous pragmatic ATLAS mirror (which broadcast
each REMIND region's shares 1:1 to its ATLAS children via config.yaml's
atlas_region_mirror.mapping, dropping tonnage entirely). One consequence:
that mirror mapping deliberately assigned South Korea (KOR) to REMIND-JPN's
trajectory rather than its true REMIND region (OAS), judging Korea's steel/
DRI technology path to track Japan's more closely than the broad OAS bucket.
This module has no such override -- it uses KOR's true REMIND region (OAS)
like every other country, a deliberate choice (not an oversight) to keep the
method uniform. atlas_region_mirror.mapping and its KOR->JPN entry are still
used by A_7's ATLAS mirror (a_7_atlas_mirror), so if the KOR override is ever
wanted here again, it can be reintroduced as an explicit per-ISO3 "use this
REMIND region instead" exception table -- see config.yaml's
atlas_region_mirror section for the original reasoning.

This is an approximation: fabrication DEMAND share is used as a proxy for
PRODUCTION share. BF_BOF-related columns are the least reliable of the set,
since blast-furnace capacity is concentrated in a few producers per bloc
while MFA fabrication demand is diffuse across all consuming countries.
"""

import sys
from pathlib import Path
from typing import Optional
import numpy as np
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

# --- PATH SETUP END ---

# Absolute REMIND-level columns to downscale per ISO3 (everything in the A_5b
# REMIND table except the share columns, which are re-derived after aggregation)
VALUE_COLS = [
    "raw_steel_demand_mt",
    "BF_BOF",
    "BF_BOF_CCS",
    "DRI_H2_EAF",
    "DRI_NG_EAF",
    "DRI_NG_EAF_CCS",
    "SCRAP_EAF",
    "Total_DRI_Steel",
    "Total_BF_BOF_Steel",
    "non_dri_steel_demand_mt",
]


def aggregate_atlas_production(
    remind_file: str,
    mfa_file: str,
    output_file: str,
    output_file_ext: Optional[str] = None,
    output_iso3_file: Optional[str] = None,
    verbose: bool = True,
) -> Optional[str]:
    """
    Build the ATLAS-region production/technology-share table by downscaling
    REMIND regional production (A_5b REMIND) with ISO3-level MFA
    fabrication-demand shares (A_6).

    Args:
        remind_file: Path to A_5b REMIND regional parquet (scenario, Year,
            remind_region, raw_steel_demand_mt, and the per-technology
            production columns in VALUE_COLS)
        mfa_file: Path to A_6 ISO3-level MFA parquet (Time, Region, region,
            region_atlas, value_mt)
        output_file: Path to output ATLAS-level parquet
        output_file_ext: Optional path to external copy (e.g. ATLAS-Trade repo)
        output_iso3_file: Optional path to write the ISO3-level intermediate
            (not mirrored externally)
        verbose: Print progress messages

    Returns:
        Path to output_file if successful, None otherwise
    """
    remind_file = Path(remind_file)
    output_file = Path(output_file)

    try:
        if not remind_file.exists():
            if verbose:
                print(f"    Error: REMIND file not found: {remind_file}")
            return None

        mfa_path = Path(mfa_file)
        if not mfa_path.exists():
            if verbose:
                print(f"    Error: MFA file not found: {mfa_path}")
            return None

        if verbose:
            print(">>> A_5b: ATLAS regional aggregation")
            print(f"    REMIND file: {remind_file}")
            print(f"    MFA file: {mfa_path}")

        # ---------------------------------------------------------------
        # Load REMIND regional production, drop the "World" aggregate row
        # ---------------------------------------------------------------
        remind = pd.read_parquet(remind_file)
        remind = remind[remind["remind_region"] != "World"].copy()

        missing_value_cols = [c for c in VALUE_COLS if c not in remind.columns]
        if missing_value_cols:
            if verbose:
                print(f"    Error: REMIND file missing expected columns: {missing_value_cols}")
            return None

        # ---------------------------------------------------------------
        # Load ISO3-level MFA demand
        # ---------------------------------------------------------------
        mfa = pd.read_parquet(mfa_path)[
            ["Time", "Region", "region", "region_atlas", "value_mt"]
        ].copy()
        mfa = mfa.rename(
            columns={"Time": "mfa_lookup_year", "Region": "iso3", "region": "remind_region"}
        )

        # ---------------------------------------------------------------
        # Hold MFA weights constant for Years beyond the MFA time range
        # ---------------------------------------------------------------
        max_mfa_year = mfa["mfa_lookup_year"].max()
        remind["mfa_lookup_year"] = remind["Year"].clip(upper=max_mfa_year)
        clipped_years = sorted(remind.loc[remind["Year"] > max_mfa_year, "Year"].unique().tolist())
        if clipped_years and verbose:
            print(
                f"    Warning: Year(s) {clipped_years} exceed MFA range (max {max_mfa_year}); "
                f"holding MFA weights constant at {max_mfa_year}"
            )

        # ---------------------------------------------------------------
        # Per-ISO3 weight within its own REMIND region, per lookup year
        # ---------------------------------------------------------------
        region_totals = mfa.groupby(["mfa_lookup_year", "remind_region"], as_index=False).agg(
            region_mfa_total=("value_mt", "sum")
        )
        iso3_weights = mfa.merge(region_totals, on=["mfa_lookup_year", "remind_region"], how="left")

        zero_denom_mask = iso3_weights["region_mfa_total"].fillna(0) == 0
        if zero_denom_mask.any() and verbose:
            bad = (
                iso3_weights.loc[zero_denom_mask, ["mfa_lookup_year", "remind_region"]]
                .drop_duplicates()
                .to_dict("records")
            )
            print(
                f"    Warning: zero MFA denominator for {len(bad)} (Year, remind_region) "
                f"pair(s); weights set to NaN: {bad}"
            )
        iso3_weights["weight"] = np.where(
            zero_denom_mask, np.nan, iso3_weights["value_mt"] / iso3_weights["region_mfa_total"]
        )

        # ---------------------------------------------------------------
        # Attach REMIND production and compute ISO3-level output for
        # every absolute value column
        # ---------------------------------------------------------------
        merged = iso3_weights.merge(
            remind[["scenario", "Year", "mfa_lookup_year", "remind_region"] + VALUE_COLS],
            on=["mfa_lookup_year", "remind_region"],
            how="inner",
        )
        for col in VALUE_COLS:
            merged[col] = merged["weight"] * merged[col]
        merged = merged.rename(columns={"region_atlas": "atlas_region"})

        iso3_out = (
            merged[
                ["scenario", "Year", "iso3", "remind_region", "atlas_region", "weight"] + VALUE_COLS
            ]
            .sort_values(["Year", "scenario", "atlas_region", "iso3"])
            .reset_index(drop=True)
        )

        if verbose:
            print(f"    ISO3-level rows: {len(iso3_out):,}")

        # ---------------------------------------------------------------
        # Aggregate to ATLAS region, then re-derive shares from tonnage
        # ---------------------------------------------------------------
        agg_kwargs = {col: (col, lambda s: s.sum(min_count=1)) for col in VALUE_COLS}
        atlas_out = (
            iso3_out.groupby(["scenario", "Year", "atlas_region"], as_index=False)
            .agg(**agg_kwargs)
            .sort_values(["Year", "scenario", "atlas_region"])
            .reset_index(drop=True)
        )

        atlas_out["DRI_Share"] = atlas_out["Total_DRI_Steel"] / atlas_out["raw_steel_demand_mt"]
        atlas_out["SCRAP_Share"] = atlas_out["SCRAP_EAF"] / atlas_out["raw_steel_demand_mt"]
        atlas_out["BF_BOF_Share"] = (
            atlas_out["Total_BF_BOF_Steel"] / atlas_out["raw_steel_demand_mt"]
        )
        atlas_out["DRI_plus_BF_BOF_Share"] = atlas_out["DRI_Share"] + atlas_out["BF_BOF_Share"]

        if verbose:
            print(f"    ATLAS-region rows: {len(atlas_out):,}")

        # ---------------------------------------------------------------
        # Save outputs
        # ---------------------------------------------------------------
        output_file.parent.mkdir(parents=True, exist_ok=True)
        atlas_out.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {output_file.stat().st_size / 1024**2:.1f} MB")

        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            atlas_out.to_parquet(
                output_file_ext, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved external copy: {output_file_ext}")

        if output_iso3_file:
            output_iso3_file = Path(output_iso3_file)
            output_iso3_file.parent.mkdir(parents=True, exist_ok=True)
            iso3_out.to_parquet(
                output_iso3_file, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved ISO3-level intermediate: {output_iso3_file}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error during ATLAS regional aggregation: {e}")
            import traceback

            traceback.print_exc()
        return None


if __name__ == "__main__":
    # For standalone testing
    import argparse

    parser = argparse.ArgumentParser(
        description="Aggregate REMIND production to ATLAS regions via MFA-weighted downscaling"
    )
    parser.add_argument(
        "--remind-file", type=str, required=True, help="Path to A_5b REMIND parquet"
    )
    parser.add_argument(
        "--mfa-file", type=str, required=True, help="Path to A_6 ISO3-level MFA parquet"
    )
    parser.add_argument(
        "--output-file", type=str, required=True, help="Path to output ATLAS-level parquet"
    )
    parser.add_argument(
        "--output-file-ext", type=str, default=None, help="Path to external copy (optional)"
    )
    parser.add_argument(
        "--output-iso3-file",
        type=str,
        default=None,
        help="Path to ISO3-level intermediate (optional)",
    )
    args = parser.parse_args()

    aggregate_atlas_production(
        remind_file=args.remind_file,
        mfa_file=args.mfa_file,
        output_file=args.output_file,
        output_file_ext=args.output_file_ext,
        output_iso3_file=args.output_iso3_file,
        verbose=True,
    )
