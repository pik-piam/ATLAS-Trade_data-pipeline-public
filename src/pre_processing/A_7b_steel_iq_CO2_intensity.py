"""Capacity-weighted average steel CO2 intensity from Steel-iq plant-level data.

This is Stage A_7b of the ATLAS-Trade data pipeline: an alternative, bottom-up companion to
A_7_CBAM_processing.py. Where A_7 derives Weighted_CO2_intensity top-down (static CBAM
regulatory benchmarks weighted by REMIND's projected technology shares), this stage derives it
bottom-up from Steel-iq's plant/furnace-group-level CO2_total_per_t and capacity - a comparison
point sourced from real plant data. The two stages coexist; this one does not feed into or
replace A_7's output.

Input is A_11a_merge_steel_iq_supply_curves.py's tidy merged CSV (one row per furnace group,
across every Steel-iq scenario, for one region_type x route_group combination), which
carries CO2_total_per_t as an optional passthrough column.

For each (mode, region) group, this stage computes:
    Weighted_CO2_intensity = sum(capacity_kt_y * CO2_total_per_t) / sum(capacity_kt_y)
over furnace groups with both a valid capacity (>0) and a valid CO2_total_per_t - pairwise, not
group-wise, so a single missing CO2 value doesn't zero out an otherwise-good group. Groups with
no usable CO2 data at all are dropped from the output entirely.

"Scenario" (the `mode` column) here is Steel-iq's own mode/scenario axis - a set of
commodity-price assumption variants, unrelated to REMIND's policy scenarios (config.yaml
remind.scenarios) used elsewhere in the pipeline. The set is not fixed here: every mode A_11a
discovers from the scenario_* folders under config/paths.py STEEL_IQ_INPUT is carried through, as
"steel-iq_<folder name without scenario_>". For the scenarios currently in use, see config.yaml
steel_iq.projection.base_modes (the modes A_11d projects forward; kept in sync with the folders),
plus any snapshot-only modes such as baseline_2035 that exist as folders but are not projected.

Uses Approach B: loads config.yaml directly in the script.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

STEEL_IQ_ROUTE_GROUPS = CONFIG.get("steel_iq", {}).get(
    "route_groups",
    {"fossil_unabated": ["fossil_unabated"], "scrap_eaf": ["scrap_eaf"]},
)
# --- PATH SETUP END ---

_REGION_COLUMN = {"ATLAS": "ATLAS_CODE", "REMIND": "remind_region"}

_CO2_COLUMN = "CO2_total_per_t"
_WEIGHT_COLUMN = "capacity_kt_y"


# --- HELPER FUNCTIONS ---


def _weighted_co2_intensity(
    df: pd.DataFrame,
    group_cols: list[str],
    value_col: str = _CO2_COLUMN,
    weight_col: str = _WEIGHT_COLUMN,
) -> pd.DataFrame:
    """Capacity-weighted average of value_col per group_cols, pairwise-NaN-safe.

    A row only contributes if it has both a positive weight and a non-null value; groups where
    no row qualifies are dropped (not returned as a NaN row) via the n_plants == 0 filter.
    """
    valid = df[weight_col].notna() & (df[weight_col] > 0) & df[value_col].notna()

    work = pd.DataFrame(
        {
            **{col: df[col] for col in group_cols},
            "_valid": valid,
            "_w": df[weight_col].where(valid),
            "_wv": (df[weight_col] * df[value_col]).where(valid),
        }
    )

    grouped = work.groupby(group_cols, as_index=False).agg(
        n_plants=("_valid", "sum"),
        capacity_used_kt_y=("_w", lambda s: s.sum(min_count=1)),
        _weighted_sum=("_wv", lambda s: s.sum(min_count=1)),
    )
    grouped["Weighted_CO2_intensity"] = grouped["_weighted_sum"] / grouped["capacity_used_kt_y"]
    grouped = grouped.drop(columns=["_weighted_sum"])

    return grouped[grouped["n_plants"] > 0].reset_index(drop=True)


# --- MAIN PROCESSING FUNCTION ---


def compute_steel_iq_co2_intensity(
    input_csv: Path, region_type: str, route_group: str, verbose: bool = True
) -> Optional[pd.DataFrame]:
    """Reduce A_11a's merged Steel-iq CSV to a capacity-weighted CO2 intensity per mode/region."""
    try:
        if region_type not in _REGION_COLUMN:
            raise KeyError(
                f"Unknown region_type '{region_type}'; expected one of {sorted(_REGION_COLUMN)}"
            )
        if route_group not in STEEL_IQ_ROUTE_GROUPS:
            raise KeyError(
                f"Unknown route_group '{route_group}'; expected one of {sorted(STEEL_IQ_ROUTE_GROUPS)}"
            )
        region_col = _REGION_COLUMN[region_type]

        df = pd.read_csv(input_csv)
        missing = {
            "mode",
            region_col,
            "furnace_group_id",
            _WEIGHT_COLUMN,
            _CO2_COLUMN,
            "year",
            "sim_run",
        }.difference(df.columns)
        if missing:
            raise KeyError(f"Missing expected columns {sorted(missing)} in {input_csv}")

        dup_counts = df.groupby(["mode", region_col, "furnace_group_id"]).size()
        duplicated = dup_counts[dup_counts > 1]
        if not duplicated.empty:
            raise ValueError(
                f"Duplicate furnace_group_id within (mode, {region_col}) groups would double-count "
                f"capacity: {duplicated.index.tolist()[:5]}"
            )

        result = _weighted_co2_intensity(df, ["mode", region_col])

        meta = df.groupby(["mode", region_col], as_index=False).agg(
            year=("year", "first"), sim_run=("sim_run", "first")
        )
        result = result.merge(meta, on=["mode", region_col], how="left")
        result["route_group"] = route_group

        result = (
            result[
                [
                    "mode",
                    region_col,
                    "route_group",
                    "n_plants",
                    "capacity_used_kt_y",
                    "Weighted_CO2_intensity",
                    "year",
                    "sim_run",
                ]
            ]
            .sort_values(["mode", region_col])
            .reset_index(drop=True)
        )

        if verbose:
            print(
                f"[OK] {region_type}/{route_group}: {len(result):,} (mode, region) groups from "
                f"{df['mode'].nunique()} modes, {df[region_col].nunique()} regions."
            )
        return result

    except Exception as e:
        if verbose:
            print(f"    Error in compute_steel_iq_co2_intensity: {e}")
            import traceback

            traceback.print_exc()
        return None


def process_steel_iq_co2_intensity(
    input_csv: Path,
    region_type: str,
    route_group: str,
    output_file: Path,
    output_file_ext: Optional[Path] = None,
    verbose: bool = True,
) -> Optional[str]:
    """Compute the weighted CO2 intensity table and save it as parquet (+ optional mirror)."""
    output_file = Path(output_file)

    if verbose:
        print(">>> A_7b: Computing Steel-iq bottom-up CO2 intensity")

    try:
        result = compute_steel_iq_co2_intensity(input_csv, region_type, route_group, verbose)
        if result is None:
            return None

        output_file.parent.mkdir(parents=True, exist_ok=True)
        result.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
        if verbose:
            print(f"    Saved: {output_file}")

        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            result.to_parquet(output_file_ext, index=False, compression="snappy", engine="pyarrow")
            if verbose:
                print(f"    Saved to external repo: {output_file_ext}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error in process_steel_iq_co2_intensity: {e}")
            import traceback

            traceback.print_exc()
        return None


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Compute capacity-weighted average Steel-iq CO2_total_per_t per (mode, region), "
            "from A_11a's merged Steel-iq CSV. Uses Approach B: loads config directly."
        )
    )
    parser.add_argument("input_csv", type=Path, help="Path to A_11a's merged Steel-iq CSV")
    parser.add_argument("output_parquet", type=Path, help="Path to output parquet")
    parser.add_argument(
        "output_parquet_ext", type=Path, help="Path to output parquet (ATLAS-Trade)"
    )
    parser.add_argument(
        "--region-type",
        type=str,
        required=True,
        choices=sorted(_REGION_COLUMN),
        help="Region type for processing",
    )
    parser.add_argument(
        "--route-group",
        type=str,
        required=True,
        choices=sorted(STEEL_IQ_ROUTE_GROUPS),
        help="Which underlying route(s) this input CSV was merged for, per config['steel_iq']['route_groups']",
    )
    args = parser.parse_args()

    output_path = process_steel_iq_co2_intensity(
        input_csv=args.input_csv,
        region_type=args.region_type,
        route_group=args.route_group,
        output_file=args.output_parquet,
        output_file_ext=args.output_parquet_ext,
    )

    if output_path is None:
        sys.exit(1)


if __name__ == "__main__":
    main()
