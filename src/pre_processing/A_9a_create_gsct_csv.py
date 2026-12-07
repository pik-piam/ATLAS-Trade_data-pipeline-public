"""Create steel supply curves from GSCT_March_2022.xlsx.

The script reads the `Data` sheet for static per-plant attributes (country, status,
production route, nominal capacity) and keeps operating BF-BOF/EAF plants. Year-specific
total cost comes from the `Detailed Data` sheet, which reports a per-plant, per-year cost
breakdown -- one row set is produced per model year configured in `config.yaml`'s
`gsct.years`. Within each (region, year), plants are sorted by that year's total cost from
low to high, and cumulative capacity is computed. The resulting CSV is written with both
REMIND and ATLAS region columns.

This is Stage A_9a of the ATLAS-Trade data pipeline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

# Add repo root to path (for config and utils)
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

atlas_trade_processed_data = repo_root.parent / "ATLAS-Trade" / "data" / "processed_data"

# Load config directly (same "Approach B" pattern used by A_9b) so gsct.years is the single
# source of truth for which model years get turned into supply curves.
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)


DEFAULT_REGION_MAP_FILE = (
    repo_root / "data" / "processed_data" / "Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv"
)

# Maps a plant's normalized "Primary production route" (Data sheet) to the normalized
# "Component" name that holds its total cost in the Detailed Data sheet's Category == "Total"
# rows. Some plants report totals for both routes; this mapping picks the one matching the
# plant's actual primary route.
ROUTE_TO_TOTAL_COMPONENT = {
    "bf-bof": "total bf/bof",
    "eaf": "total eaf",
}


def _normalize_text(value: object) -> str:
    """Normalize text for safe, case-insensitive comparisons."""
    if pd.isna(value):
        return ""
    return str(value).strip().lower()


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


def _clean_country_name(value: object) -> str:
    """Normalize country names for matching against REMIND aliases."""
    if pd.isna(value):
        return ""
    return str(value).strip()


def _build_plant_year_costs(
    detail_df: pd.DataFrame, route_map: pd.Series, years: list[int]
) -> pd.DataFrame:
    """Reconstruct per-plant, per-year total cost from the Detailed Data sheet.

    For each plant, selects the Category == "Total" row whose Component matches the
    plant's own primary production route (some plants report totals for both routes).
    """
    detail_df = detail_df.copy()
    detail_df["Model Year"] = pd.to_numeric(detail_df["Model Year"], errors="coerce")
    detail_df["Value"] = pd.to_numeric(detail_df["Value"], errors="coerce")
    detail_df["Category"] = detail_df["Category"].map(_normalize_text)
    detail_df["Component"] = detail_df["Component"].map(_normalize_text)

    totals = detail_df[
        (detail_df["Category"] == "total") & (detail_df["Model Year"].isin(years))
    ].copy()

    unrecognized_routes = sorted(set(route_map.unique()) - set(ROUTE_TO_TOTAL_COMPONENT))
    if unrecognized_routes:
        print(
            f"Warning: {len(unrecognized_routes)} production route(s) have no known "
            f"'Detailed Data' total-cost component and will be dropped: {unrecognized_routes}"
        )

    totals["wanted_component"] = totals["Plant ID"].map(route_map).map(ROUTE_TO_TOTAL_COMPONENT)

    plant_year_costs = (
        totals[totals["Component"] == totals["wanted_component"]]
        .rename(columns={"Value": "Total cost"})[["Plant ID", "Model Year", "Total cost"]]
        .dropna(subset=["Total cost"])
    )
    plant_year_costs["Model Year"] = plant_year_costs["Model Year"].astype(int)

    available_years = set(plant_year_costs["Model Year"].unique())
    missing_years = sorted(set(years) - available_years)
    if missing_years:
        raise ValueError(
            f"Configured gsct.years {missing_years} not found in 'Detailed Data' sheet "
            f"(available years: {sorted(available_years)})."
        )

    expected_plant_years = {(pid, y) for pid in route_map.index for y in years}
    found_plant_years = set(zip(plant_year_costs["Plant ID"], plant_year_costs["Model Year"]))
    missing_plant_years = expected_plant_years - found_plant_years
    if missing_plant_years:
        missing_plants = sorted({pid for pid, _ in missing_plant_years})
        print(
            f"Warning: {len(missing_plant_years)} (plant, year) combination(s) across "
            f"{len(missing_plants)} operating plant(s) have no matching 'Detailed Data' "
            f"total-cost row and will be dropped."
        )

    return plant_year_costs


def create_gsct_steel_supply_curves(
    input_file: Path,
    region_map_file: Path,
    years: list[int] | None = None,
) -> pd.DataFrame:
    """Build steel supply curves from the GSCT workbook with REMIND and ATLAS region columns."""
    input_file = Path(input_file)
    region_map_file = Path(region_map_file)
    years = list(years) if years is not None else list(CONFIG["gsct"]["years"])

    if not input_file.exists():
        raise FileNotFoundError(f"Input workbook not found: {input_file}")
    if not region_map_file.exists():
        raise FileNotFoundError(f"Region map file not found: {region_map_file}")

    df = pd.read_excel(input_file, sheet_name="Data")
    detail_df = pd.read_excel(input_file, sheet_name="Detailed Data")

    # Load combined region mapping which includes ATLAS_CODE
    region_df = utils.load_and_clean_region_map(region_map_file)
    alias_map = utils.create_region_alias_map(region_df, clean_names=True)
    alias_map = alias_map.drop_duplicates(subset=["country"]).copy()
    alias_map["country"] = alias_map["country"].map(_clean_country_name)

    required_cols = [
        "Plant ID",
        "Country",
        "Status",
        "Primary production route",
        "Nominal capacity (kt/y)",
    ]
    missing = [col for col in required_cols if col not in df.columns]
    if missing:
        raise KeyError(f"Missing required columns in GSCT workbook 'Data' sheet: {missing}")

    required_detail_cols = ["Plant ID", "Model Year", "Category", "Component", "Value"]
    missing_detail = [col for col in required_detail_cols if col not in detail_df.columns]
    if missing_detail:
        raise KeyError(
            f"Missing required columns in GSCT workbook 'Detailed Data' sheet: {missing_detail}"
        )

    df = df.copy()
    df["Country"] = df["Country"].astype(str).str.strip()
    df["Status"] = df["Status"].map(_normalize_text)
    df["Primary production route"] = df["Primary production route"].map(_normalize_text)
    df["Nominal capacity (kt/y)"] = pd.to_numeric(df["Nominal capacity (kt/y)"], errors="coerce")

    # Keep all operating plants and their static (year-independent) attributes.
    filtered = df[df["Status"] == "operating"].copy()
    filtered = filtered.dropna(subset=["Country", "Nominal capacity (kt/y)"])
    filtered["country"] = filtered["Country"].map(_clean_country_name)

    # Reconstruct year-specific Total cost per plant from the Detailed Data sheet, then
    # replace the Data sheet's own single-year Model Year/Total cost with the multi-year
    # values before expanding to one row per (operating plant, configured year).
    route_map = filtered.set_index("Plant ID")["Primary production route"]
    plant_year_costs = _build_plant_year_costs(detail_df, route_map, years)
    filtered = filtered.drop(columns=["Model Year", "Total cost"], errors="ignore")
    filtered = filtered.merge(plant_year_costs, on="Plant ID", how="inner")

    # Merge with alias map to get iso3, RegionCode, and ATLAS_CODE
    # The alias_map contains all region columns from the combined mapping
    filtered = filtered.merge(
        alias_map,  # This includes: country, iso3, RegionCode, ATLAS_CODE, etc.
        on="country",
        how="left",
    )

    unmapped = filtered["iso3"].isna()
    if unmapped.any():
        unmapped_countries = sorted(filtered.loc[unmapped, "country"].dropna().unique().tolist())
        print(
            f"Warning: {len(unmapped_countries)} country names could not be mapped to ISO3/region codes."
        )
        preview = ", ".join(unmapped_countries[:20])
        if preview:
            suffix = " ..." if len(unmapped_countries) > 20 else ""
            print(f"Unmapped country preview: {preview}{suffix}")

    filtered = filtered.sort_values(
        ["RegionCode", "Model Year", "Total cost", "Nominal capacity (kt/y)"]
    )
    filtered["supply_curve_rank"] = filtered.groupby(["RegionCode", "Model Year"]).cumcount() + 1
    filtered["cumulative_capacity_kt_y"] = filtered.groupby(
        ["RegionCode", "Model Year", "Primary production route"]
    )["Nominal capacity (kt/y)"].cumsum()
    filtered = utils.add_eur_column(
        filtered, "Model Year", "Total cost", output_col="total_cost_eur_per_t"
    )

    out = filtered[
        [
            "country",
            "iso3",
            "RegionCode",
            "ATLAS_CODE",  # NEW: Include ATLAS_CODE from combined mapping
            "Country",
            "supply_curve_rank",
            "Primary production route",
            "Status",
            "Nominal capacity (kt/y)",
            "Total cost",
            "total_cost_eur_per_t",
            "cumulative_capacity_kt_y",
            "Model Year",
            "Region",
            "Plant ID",
            "Plant name (English)",
        ]
    ].copy()

    out = out.rename(
        columns={
            "Country": "country_name",
            "RegionCode": "remind_region",
            "Primary production route": "primary_production_route",
            "Status": "status",
            "Nominal capacity (kt/y)": "nominal_capacity_kt_y",
            "Total cost": "total_cost_usd_per_t",
            "cumulative_capacity_kt_y": "cumulative_capacity_kt_y",
            "Model Year": "model_year",
            "Region": "gsct_region",
            "Plant ID": "plant_id",
            "Plant name (English)": "plant_name",
        }
    )

    out = out[
        [
            "country",
            "iso3",
            "remind_region",
            "ATLAS_CODE",  # NEW: Include ATLAS_CODE in output
            "gsct_region",
            "supply_curve_rank",
            "primary_production_route",
            "status",
            "nominal_capacity_kt_y",
            "total_cost_usd_per_t",
            "total_cost_eur_per_t",
            "cumulative_capacity_kt_y",
            "model_year",
            "plant_id",
            "plant_name",
        ]
    ]

    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create steel supply curves from the GSCT workbook."
    )
    parser.add_argument(
        "excel_file",
        type=Path,
        help="Path to GSCT_March_2022.xlsx.",
    )
    parser.add_argument(
        "region_map_file",
        type=Path,
        help="Path to Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv.",
    )
    parser.add_argument(
        "output_csv",
        type=Path,
        help="Path to output CSV.",
    )
    parser.add_argument(
        "output_csv_ext",
        type=Path,
        help="Path to output CSV in ATLAS-Trade.",
    )
    args = parser.parse_args()

    out = create_gsct_steel_supply_curves(args.excel_file, args.region_map_file)

    # Write to local path
    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output_csv, index=False)

    # Write to external path (ATLAS-Trade)
    args.output_csv_ext.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output_csv_ext, index=False)

    print(f"Wrote {len(out):,} rows to {args.output_csv}")
    print(f"Mirrored CSV to {args.output_csv_ext}")


if __name__ == "__main__":
    main()
