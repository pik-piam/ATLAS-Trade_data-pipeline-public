"""Merge Steel-iq per-region steel supply-curve CSVs across every scenario mode.

Steel-iq raw data (data/raw_data/Steel-iq_cost_curves) is plant/furnace-group-level grey-steel
cost-curve output, organised into one folder per "mode" directly under the input dir:
    scenario_<name>/<route>/{ATLAS_region,REMIND_region}/supply_curve_steel_<route>_<region>_<year>.csv
with <route> in {fossil_unabated, scrap_eaf}. Each scenario_* folder sits directly above <route>.

For a given region_type (ATLAS/REMIND) and route_group (fossil_unabated/scrap_eaf/combined, see
config["steel_iq"]["route_groups"]), this script:
1) Discovers every mode folder directly under the input dir (no config list to maintain - a new
   folder is simply a new mode next run).
2) Reads every region CSV for the route(s) in the route_group, tagging each row with its source
   route and mode. A region present in only one route (e.g. ATLAS CAM, which only has scrap_eaf
   capacity) simply contributes rows from that one route - no special-casing needed.
3) Recomputes supply_curve_rank and cumulative_capacity_kt_y from scratch per (mode, region), from
   the combined/sorted rows - the source files' own `clearing_capacity` column is only valid within
   a single route's file and is not reused, so fossil_unabated-only, scrap_eaf-only, and combined
   all go through the same recompute step.
4) Converts production_cost (USD/t) to EUR/t using cet_units, via the nearest supported year at
   or before the data's year (the pinned cet-units version supports USD/EUR pairs only through
   2024, while Steel-iq data is dated 2025).

This is Stage A_11a of the ATLAS-Trade data pipeline.
Uses Approach B: loads config.yaml directly in the script.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from cet_units import Quantity as Q

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

# Add repo root to path (for config and utils)
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

# Load config directly (Approach B)
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

# Steel-iq input directory comes from the central path authority (config/paths.py).
from config import paths as P

STEEL_IQ_CONFIG = CONFIG.get("steel_iq", {})
STEEL_IQ_INPUT_DIR = P.STEEL_IQ_INPUT
STEEL_IQ_PRODUCT = STEEL_IQ_CONFIG.get("product", "steel")
STEEL_IQ_ROUTE_GROUPS = STEEL_IQ_CONFIG.get(
    "route_groups",
    {"fossil_unabated": ["fossil_unabated"], "scrap_eaf": ["scrap_eaf"]},
)

_SCENARIO_FOLDER_PREFIX = "scenario_"
_STEEL_IQ_MODE_PREFIX = "steel-iq_"

_REGION_FOLDER = {"ATLAS": "ATLAS_region", "REMIND": "REMIND_region"}
_REGION_COLUMN = {"ATLAS": "ATLAS_CODE", "REMIND": "remind_region"}

_CORE_COLUMNS = [
    "furnace_group_id",
    "plant_id",
    "plant_group_id",
    "technology",
    "iso3",
    "production_cost",
    "capacity",
]

# Optional passthrough: CO2 columns may not be present in all modes - kept as NaN rather
# than raising. Consumed downstream by A_7b_steel_iq_CO2_intensity.py.
_CO2_COLUMN = "CO2_total_per_t"


# --- HELPER FUNCTIONS ---


def _discover_modes(input_dir: Path) -> list[str]:
    """List every mode folder directly under input_dir (scenario_* folders)."""
    modes = [p.name for p in Path(input_dir).iterdir() if p.is_dir()]
    if not modes:
        raise FileNotFoundError(f"No mode folders found under: {input_dir}")
    return sorted(modes)


def _resolve_mode_dir(input_dir: Path, mode_folder: str) -> Path:
    """Return the directory holding <route>/ folders for a given mode folder.

    All mode folders (scenario_*) hold <route>/ directly.
    """
    mode_root = Path(input_dir) / mode_folder
    return mode_root


def _mode_label(mode_folder: str) -> str:
    """Map a raw mode folder name to its steel-iq_-prefixed mode label."""
    if mode_folder.startswith(_SCENARIO_FOLDER_PREFIX):
        return f"{_STEEL_IQ_MODE_PREFIX}{mode_folder[len(_SCENARIO_FOLDER_PREFIX):]}"
    raise ValueError(
        f"Unrecognized Steel-iq mode folder '{mode_folder}': expected a '{_SCENARIO_FOLDER_PREFIX}...' folder."
    )


def _parse_region_year(file_path: Path, product: str, route: str) -> tuple[str, int]:
    """Parse region code and year from 'supply_curve_<product>_<route>_<region>_<year>.csv'."""
    prefix = f"supply_curve_{product}_{route}_"
    stem = file_path.stem
    if not stem.startswith(prefix):
        raise ValueError(f"Filename '{file_path.name}' does not match expected prefix '{prefix}'.")
    remainder = stem[len(prefix) :]
    region_part, _, year_part = remainder.rpartition("_")
    if not region_part or not year_part.isdigit():
        raise ValueError(f"Could not parse region/year from filename '{file_path.name}'.")
    return region_part.upper(), int(year_part)


def _load_route_region_csv(file_path: Path, region: str, route: str, year: int) -> pd.DataFrame:
    """Read one Steel-iq CSV, keeping only the core columns needed for the supply curve."""
    df = pd.read_csv(file_path)
    missing = set(_CORE_COLUMNS).difference(df.columns)
    if missing:
        raise KeyError(f"Missing expected columns {sorted(missing)} in {file_path}")

    out = df[_CORE_COLUMNS].copy()
    out[_CO2_COLUMN] = (
        pd.to_numeric(df[_CO2_COLUMN], errors="coerce") if _CO2_COLUMN in df.columns else np.nan
    )
    out["region"] = region
    out["route"] = route
    out["year"] = year
    out["sim_run"] = file_path.parents[2].name
    return out


def _collect_region_type_data(
    mode_dir: Path, region_type: str, route_group: str, product: str
) -> pd.DataFrame | None:
    """Gather rows for every region CSV under the route(s) belonging to route_group.

    `mode_dir` is the already-resolved directory holding <route>/ folders for one mode
    (see `_resolve_mode_dir`). Returns None (with a warning) if this mode has no matching
    CSVs yet - e.g. a scenario_* folder whose Steel-iq simulation is still being generated -
    so one incomplete mode doesn't fail the merge for every other, already-complete mode.
    """
    if route_group not in STEEL_IQ_ROUTE_GROUPS:
        raise KeyError(
            f"Unknown route_group '{route_group}'; expected one of {sorted(STEEL_IQ_ROUTE_GROUPS)}"
        )
    if region_type not in _REGION_FOLDER:
        raise KeyError(
            f"Unknown region_type '{region_type}'; expected one of {sorted(_REGION_FOLDER)}"
        )

    region_folder = _REGION_FOLDER[region_type]
    routes = STEEL_IQ_ROUTE_GROUPS[route_group]

    frames: list[pd.DataFrame] = []
    for route in routes:
        folder = mode_dir / route / region_folder
        if not folder.is_dir():
            print(f"[WARN] Route folder not found, skipping: {folder}")
            continue

        prefix = f"supply_curve_{product}_{route}_"
        csv_files = sorted(folder.glob(f"{prefix}*.csv"))
        if not csv_files:
            print(f"[WARN] No CSV files found in: {folder}")
            continue

        for csv_file in csv_files:
            region, year = _parse_region_year(csv_file, product, route)
            frames.append(_load_route_region_csv(csv_file, region, route, year))

    if not frames:
        print(
            f"[WARN] No Steel-iq CSV files found for region_type={region_type}, "
            f"route_group={route_group} under {mode_dir}; skipping this mode "
            "(folder likely still being populated)."
        )
        return None

    combined = pd.concat(frames, ignore_index=True)

    years = combined["year"].unique()
    if len(years) > 1:
        raise ValueError(f"Inconsistent years found across Steel-iq input files: {sorted(years)}")

    print(
        f"[OK] {region_type}/{route_group}: read {len(frames)} files from "
        f"{mode_dir.name}, {combined['region'].nunique()} regions, {len(combined):,} plant rows."
    )
    return combined


def _nearest_supported_usd_year(year: int, min_year: int = 1800) -> int:
    """Find the nearest cet_units-supported USD/EUR year at or before `year`."""
    for candidate in range(int(year), min_year - 1, -1):
        try:
            Q(f"USD_{candidate}")
            Q(f"EUR_{candidate}")
            return candidate
        except Exception:
            continue
    raise ValueError(f"No cet_units-supported USD/EUR year found at or before {year}.")


def _usd_to_eur_rate(year: int) -> float:
    """1 USD_<supported year> expressed in EUR_<supported year>, via cet_units."""
    supported_year = _nearest_supported_usd_year(year)
    if supported_year != int(year):
        print(f"[INFO] USD/EUR_{year} unavailable in cet_units; using {supported_year} instead.")
    return float(Q(f"USD_{supported_year}").to(f"EUR_{supported_year}").m)


def _build_tidy_supply_curves(combined: pd.DataFrame, region_col: str) -> pd.DataFrame:
    """Recompute rank/cumulative capacity per (mode, region) and add the EUR/t cost column."""
    df = combined.copy()
    df["production_cost"] = pd.to_numeric(df["production_cost"], errors="coerce")
    df["capacity"] = pd.to_numeric(df["capacity"], errors="coerce")
    df = df.dropna(subset=["production_cost", "capacity", "region"])

    df = df.sort_values(["mode", "region", "production_cost"]).reset_index(drop=True)
    df["supply_curve_rank"] = df.groupby(["mode", "region"]).cumcount() + 1
    df["capacity_kt_y"] = df["capacity"] / 1000.0
    df["cumulative_capacity_kt_y"] = df.groupby(["mode", "region"])["capacity_kt_y"].cumsum()

    year = int(df["year"].iloc[0])
    eur_rate = _usd_to_eur_rate(year)
    df["production_cost_usd_per_t"] = df["production_cost"]
    df["production_cost_eur_per_t"] = df["production_cost"] * eur_rate

    df = df.rename(columns={"region": region_col})

    out_cols = [
        "mode",
        region_col,
        "supply_curve_rank",
        "furnace_group_id",
        "plant_id",
        "plant_group_id",
        "technology",
        "route",
        "iso3",
        "production_cost_usd_per_t",
        "production_cost_eur_per_t",
        "capacity_kt_y",
        "cumulative_capacity_kt_y",
        _CO2_COLUMN,
        "year",
        "sim_run",
    ]
    return df[out_cols]


def _write_csv_copy(df: pd.DataFrame, local_path: Path, external_dir: Path) -> Path:
    """Write CSV locally and mirror it into the sibling ATLAS-Trade processed_data folder."""
    local_path = Path(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(local_path, index=False)

    external_dir = Path(external_dir)
    external_dir.mkdir(parents=True, exist_ok=True)
    mirrored_path = external_dir / local_path.name
    df.to_csv(mirrored_path, index=False)
    return mirrored_path


# --- MAIN PROCESSING FUNCTION ---


def process_steel_iq_supply_curves(
    input_dir: Path, region_type: str, route_group: str
) -> pd.DataFrame:
    """Merge Steel-iq CSVs for one region_type/route_group across every mode into one tidy frame."""
    input_dir = Path(input_dir)
    region_col = _REGION_COLUMN[region_type]

    mode_frames: list[pd.DataFrame] = []
    for mode_folder in _discover_modes(input_dir):
        mode_dir = _resolve_mode_dir(input_dir, mode_folder)
        combined = _collect_region_type_data(mode_dir, region_type, route_group, STEEL_IQ_PRODUCT)
        if combined is None:
            continue
        combined["mode"] = _mode_label(mode_folder)
        mode_frames.append(combined)

    if not mode_frames:
        raise ValueError(
            f"No Steel-iq data found for region_type={region_type}, route_group={route_group} "
            f"in any mode folder under {input_dir}."
        )

    all_modes = pd.concat(mode_frames, ignore_index=True)
    return _build_tidy_supply_curves(all_modes, region_col)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Merge Steel-iq steel supply-curve CSVs from the latest simulation run into one "
            "tidy CSV per region_type/route_group. Uses Approach B: loads config directly."
        )
    )
    parser.add_argument("output_csv", type=Path, help="Path to output CSV")
    parser.add_argument("output_csv_ext", type=Path, help="Path to output CSV (ATLAS-Trade)")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=STEEL_IQ_INPUT_DIR,
        help="Directory containing Steel-iq scenario_* folders. Defaults to config/paths.py STEEL_IQ_INPUT.",
    )
    parser.add_argument(
        "--region-type",
        type=str,
        required=True,
        choices=sorted(_REGION_FOLDER),
        help="Region type for processing",
    )
    parser.add_argument(
        "--route-group",
        type=str,
        required=True,
        choices=sorted(STEEL_IQ_ROUTE_GROUPS),
        help="Which underlying route(s) to merge, per config['steel_iq']['route_groups']",
    )
    args = parser.parse_args()

    tidy = process_steel_iq_supply_curves(
        input_dir=args.input_dir, region_type=args.region_type, route_group=args.route_group
    )

    mirrored = _write_csv_copy(tidy, args.output_csv, args.output_csv_ext.parent)

    region_col = _REGION_COLUMN[args.region_type]
    print(f"Regions covered: {sorted(tidy[region_col].unique())}")
    print(f"Wrote {len(tidy):,} rows to {args.output_csv}")
    print(f"Wrote {len(tidy):,} rows to {mirrored}")


if __name__ == "__main__":
    main()
