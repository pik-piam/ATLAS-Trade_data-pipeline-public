# ============================================================================
# A_5e: GEM steelmaking capacity (raw tracker files -> units -> stock -> regional levels/growth)
# ============================================================================
"""
Build a regional steelmaking-capacity history from the Global Energy Monitor (GEM) Global Iron and
Steel Tracker, at unit level.

Inputs (raw GEM downloads, June 2026 V1):
    Steel_unit_data_...xlsx     sheets Basic oxygen / Electric arc / Induction / Open hearth furnaces
    Plant-level_data_...xlsx    sheets 'Plant data' (plant start and plant-level dates) and
                                'Plant capacities and status' (plant x status capacities)

Steps
    A_5e-1  units      one row per steel-making unit with capacity, start year and removal year
    A_5e-2  iso3       year-end capacity stock per country and technology (BOF, EAF_IF, combined)
    A_5e-3  regional   stock summed to REMIND / ATLAS regions plus yearly and rolling 5-year growth

Why unit level: GEM tracks status and dates per unit. Giving every unit of a plant x status row the
plant's earliest start date (as the plant capacity sheet implies) overstates the early stock by
roughly a quarter around 2000; each unit's own start date does not.

Stock rule (year-end convention): a unit's capacity counts in year t if start_year <= t and it has
not been removed by t (removal_year > t, or no removal year).
    * operating / operating pre-retirement -- removed only by a retired year. Idled and
      pre-retirement dates never remove them, and a retired year after the last stock year keeps the
      unit (GEM date rules 1-3 for operating units).
    * retired -- removed at the retired year (fallback: idled, then pre-retirement year); without any
      date the unit is dropped and logged.
    * mothballed / mothballed pre-retirement -- removed at the EARLIEST of idled, pre-retirement and
      retired year; undated units stay counted through the last year and are flagged
      (``mothballed_undated``).
Closure dates (retired / idled / pre-retirement): the unit's own date, else the plant-level date of
the same kind ('Plant data' sheet; GEM records it for the whole plant, almost always empty for partly
retired plants). ``removal_date_level`` says which level supplied the removal year.
Start year: unit start date, else the plant x status row's start date, else the plant start date.
Units without any start year or without a numeric capacity are dropped and logged.

Technologies: BOF = basic oxygen furnaces; EAF_IF = electric arc + induction furnaces; combined = all
steel-making capacity, i.e. BOF + EAF + IF + other/unspecified (open hearth units and plant x status
rows whose 'Other/unspecified steel capacity' is not covered by an open hearth unit sheet entry;
these rows use plant-level dates).
"""

from __future__ import annotations

import re
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils
from src.pre_processing.A_4_WorldSteel_Steel_Production_data_processing import get_region_column
from src.pre_processing.A_5_capacity_growth_utils import growth_tables, write_parquet

# --- PATH SETUP END ---

STEEL_UNIT_SHEETS = {
    "BOF": "Basic oxygen furnaces",
    "EAF": "Electric arc furnaces",
    "IF": "Induction furnaces",
    "OHF": "Open hearth furnaces",
}
PLANT_DATA_SHEET = "Plant data"
PLANT_CAPACITY_SHEET = "Plant capacities and status"

# short key -> header prefix (matched case-insensitively; must identify exactly one column)
UNIT_COLUMNS = {
    "plant_id": "GEM plant ID",
    "unit_id": "GEM unit ID",
    "unit_name": "Unit name",
    "country": "Country/area",
    "status": "Unit status",
    "start": "Start date",
    "pre": "Pre-retirement announcement date",
    "idle": "Idled date",
    "retired": "Retired date",
    "capacity_ttpa": "Current capacity (ttpa)",
}
PLANT_DATA_COLUMNS = {
    "plant_id": "GEM plant ID",
    "country": "Country/area",
    "start": "Start date",
    "pre": "Pre-retirement announcement date",
    "idle": "Idled date",
    "retired": "Retired date",
}
PLANT_CAPACITY_COLUMNS = {
    "plant_id": "GEM plant ID",
    "plant_name": "Plant name (English)",
    "country": "Country/area",
    "status": "Status",
    "start": "Start date",
    "other_ttpa": "Other/unspecified steel capacity",
}

DEFAULT_STOCK_STATUSES = (
    "operating",
    "operating pre-retirement",
    "mothballed",
    "mothballed pre-retirement",
    "retired",
)
MOTHBALLED = {"mothballed", "mothballed pre-retirement"}
NO_REMOVAL = 9999
OTHER_TOLERANCE_TTPA = 0.5
TECHNOLOGY_GROUP = {"BOF": "BOF", "EAF": "EAF_IF", "IF": "EAF_IF", "OHF": "OTHER", "OTHER": "OTHER"}
STOCK_TECHNOLOGIES = ("BOF", "EAF_IF", "combined")
LOG_COLUMNS = [
    "plant_id",
    "unit_id",
    "unit_name",
    "country",
    "technology",
    "status",
    "reason",
    "detail",
]


def gem_config() -> dict:
    return utils.get_config().get("gem_capacity", {})


# ----------------------------------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------------------------------
def parse_year(value) -> Optional[int]:
    """Year of a GEM date cell ('YYYY', 'YYYY-MM-DD', 'unknown', ...). A range 'A - B' -> midpoint."""
    if value is None:
        return None
    if isinstance(value, (datetime, pd.Timestamp)):
        return None if pd.isna(value) else int(value.year)
    if isinstance(value, (int, float, np.integer, np.floating)):
        if pd.isna(value) or not 1000 <= float(value) <= 3000:
            return None
        return int(value)
    years = [int(y) for y in re.findall(r"(?<!\d)(\d{4})(?!\d)", str(value))]
    if not years:
        return None
    return int(np.floor((years[0] + years[-1]) / 2 + 0.5))


def parse_capacity_ttpa(value) -> Optional[float]:
    """Numeric capacity in ttpa; blank or text ('unknown', '>0') -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        return None if pd.isna(value) else float(value)
    try:
        return float(str(value).strip().replace(",", ""))
    except ValueError:
        return None


def first_year(*years: Optional[int]) -> Optional[int]:
    return next((y for y in years if y is not None), None)


def _resolve_columns(df: pd.DataFrame, prefixes: dict[str, str], sheet: str) -> pd.DataFrame:
    """Rename the columns matched by header prefix to short keys and keep only those."""
    rename = {}
    for key, prefix in prefixes.items():
        hits = [c for c in df.columns if str(c).lower().startswith(prefix.lower())]
        if len(hits) != 1:
            raise KeyError(f"Sheet '{sheet}': expected one column starting with {prefix!r}: {hits}")
        rename[hits[0]] = key
    return df[list(rename)].rename(columns=rename)


# ----------------------------------------------------------------------------------------------
# Reading the raw workbooks
# ----------------------------------------------------------------------------------------------
def read_steel_units(steel_unit_file: str | Path) -> pd.DataFrame:
    """All steel-making units from the four furnace sheets, with a ``technology`` column."""
    frames = []
    for technology, sheet in STEEL_UNIT_SHEETS.items():
        raw = pd.read_excel(steel_unit_file, sheet_name=sheet, dtype=object)
        frame = _resolve_columns(raw, UNIT_COLUMNS, sheet)
        frame["technology"] = technology
        frames.append(frame)
    units = pd.concat(frames, ignore_index=True)
    units["status"] = units["status"].astype(str).str.strip().str.lower()
    return units


def read_plant_tables(plant_file: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """('Plant data', 'Plant capacities and status') with short column names."""
    plant_data = _resolve_columns(
        pd.read_excel(plant_file, sheet_name=PLANT_DATA_SHEET, dtype=object),
        PLANT_DATA_COLUMNS,
        PLANT_DATA_SHEET,
    )
    plant_caps = _resolve_columns(
        pd.read_excel(plant_file, sheet_name=PLANT_CAPACITY_SHEET, dtype=object),
        PLANT_CAPACITY_COLUMNS,
        PLANT_CAPACITY_SHEET,
    )
    plant_caps["status"] = plant_caps["status"].astype(str).str.strip().str.lower()
    return plant_data, plant_caps


# ----------------------------------------------------------------------------------------------
# Removal rules
# ----------------------------------------------------------------------------------------------
def removal_rule(
    status: str, retired: Optional[int], idle: Optional[int], pre: Optional[int]
) -> tuple[Optional[int], str, bool, bool]:
    """(removal_year, source, mothballed_undated, dropped) for a unit with this status and dates."""
    if status in MOTHBALLED:
        candidates = ((idle, "idled"), (pre, "pre-retirement"), (retired, "retired"))
        dated = [(y, s) for y, s in candidates if y is not None]
        if not dated:
            return None, "undated", True, False
        year, source = min(dated, key=lambda t: t[0])
        return year, source, False, False
    if status == "retired":
        for year, source in ((retired, "retired"), (idle, "idled"), (pre, "pre-retirement")):
            if year is not None:
                return year, source, False, False
        return None, "undated", False, True
    return retired, ("retired" if retired is not None else "none"), False, False


# ----------------------------------------------------------------------------------------------
# A_5e-1: unit table
# ----------------------------------------------------------------------------------------------
def _other_capacity_records(plant_caps: pd.DataFrame, units: pd.DataFrame) -> list[dict]:
    """Plant x status rows with 'Other/unspecified steel capacity' not covered by open hearth units."""
    ohf = units[units["technology"] == "OHF"].copy()
    ohf["cap_ttpa"] = ohf["capacity_ttpa"].map(parse_capacity_ttpa).fillna(0.0)
    ohf_sum = ohf.groupby(["plant_id", "status"])["cap_ttpa"].sum()
    records = []
    for row in plant_caps.to_dict("records"):
        other = parse_capacity_ttpa(row["other_ttpa"]) or 0.0
        residual = other - float(ohf_sum.get((row["plant_id"], row["status"]), 0.0))
        if residual <= OTHER_TOLERANCE_TTPA:
            continue
        records.append(
            {
                "plant_id": row["plant_id"],
                "unit_id": None,
                "unit_name": f"{row['plant_name']} (other/unspecified)",
                "country": row["country"],
                "technology": "OTHER",
                "status": row["status"],
                "capacity_ttpa": residual,
                "start": row["start"],
                "retired": None,
                "idle": None,
                "pre": None,
                "row_source": "plant_row",
            }
        )
    return records


def build_unit_table(
    steel_unit_file: str | Path,
    plant_file: str | Path,
    stock_statuses: Optional[tuple[str, ...]] = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Unit table (units that enter the stock) and a log of dropped / fallback / undated units."""
    statuses = set(stock_statuses or gem_config().get("stock_statuses") or DEFAULT_STOCK_STATUSES)
    units = read_steel_units(steel_unit_file)
    plant_data, plant_caps = read_plant_tables(plant_file)

    plant_start: dict = {}
    for plant_id, value in zip(plant_data["plant_id"], plant_data["start"]):
        year = parse_year(value)
        if year is not None:
            plant_start[plant_id] = year
    plant_dates: dict = {}
    for row in plant_data.to_dict("records"):
        plant_dates[row["plant_id"]] = {
            key: parse_year(row[key]) for key in ("retired", "idle", "pre")
        }
    row_start: dict = {}
    for plant_id, status, value in zip(
        plant_caps["plant_id"], plant_caps["status"], plant_caps["start"]
    ):
        year = parse_year(value)
        if year is not None:
            row_start.setdefault((plant_id, status), year)

    records = [
        {**rec, "row_source": "unit"}
        for rec in units.to_dict("records")
        if rec["status"] in statuses
    ]
    records += [
        rec for rec in _other_capacity_records(plant_caps, units) if rec["status"] in statuses
    ]

    used, log = [], []

    def note(rec, reason, detail=""):
        log.append(
            {
                "plant_id": rec["plant_id"],
                "unit_id": rec["unit_id"],
                "unit_name": rec["unit_name"],
                "country": rec["country"],
                "technology": rec["technology"],
                "status": rec["status"],
                "reason": reason,
                "detail": detail,
            }
        )

    for rec in records:
        capacity_ttpa = parse_capacity_ttpa(rec["capacity_ttpa"])
        if capacity_ttpa is None or capacity_ttpa <= 0:
            note(rec, "dropped: no numeric capacity", f"capacity cell {rec['capacity_ttpa']!r}")
            continue
        capacity_mt = capacity_ttpa / 1000.0

        unit_start = parse_year(rec["start"])
        if unit_start is not None:
            start, start_source = unit_start, ("unit" if rec["row_source"] == "unit" else "row")
        elif (rec["plant_id"], rec["status"]) in row_start:
            start, start_source = row_start[(rec["plant_id"], rec["status"])], "plant_status_row"
        elif rec["plant_id"] in plant_start:
            start, start_source = plant_start[rec["plant_id"]], "plant"
        else:
            note(rec, "dropped: no start year", f"{capacity_mt:.3f} Mt")
            continue

        # unit-level closure dates first, the plant-level date of the same kind as fallback
        plant_level = plant_dates.get(rec["plant_id"], {})
        years, levels = {}, {}
        for key, source in (("retired", "retired"), ("idle", "idled"), ("pre", "pre-retirement")):
            unit_year = parse_year(rec[key])
            if unit_year is not None:
                years[key], levels[source] = unit_year, "unit"
            else:
                years[key], levels[source] = plant_level.get(key), "plant"
        removal, removal_source, undated, dropped = removal_rule(
            rec["status"], years["retired"], years["idle"], years["pre"]
        )
        if dropped:
            note(rec, "dropped: retired without any date", f"{capacity_mt:.3f} Mt")
            continue
        removal_level = levels.get(removal_source) if removal is not None else None
        if start_source in {"plant_status_row", "plant"}:
            note(rec, "start year fallback", f"{start_source} start {start}")
        if removal_level == "plant":
            note(rec, "plant-level closure date used", f"{removal_source} {removal}")
        if undated:
            note(rec, "mothballed, undated: counted through last year", f"{capacity_mt:.3f} Mt")
        if removal_source in {"idled", "pre-retirement"} and rec["status"] == "retired":
            note(
                rec, "retired without retired date: proxy date used", f"{removal_source} {removal}"
            )
        if removal is not None and removal <= start:
            note(rec, "removal not after start: never counted", f"start {start}, removal {removal}")

        used.append(
            {
                "plant_id": rec["plant_id"],
                "unit_id": rec["unit_id"],
                "unit_name": rec["unit_name"],
                "country": rec["country"],
                "technology": rec["technology"],
                "status": rec["status"],
                "capacity_mt": capacity_mt,
                "start_year": start,
                "start_source": start_source,
                "removal_year": removal,
                "removal_source": removal_source,
                "removal_date_level": removal_level,
                "mothballed_undated": undated,
            }
        )

    if not used:
        raise ValueError("No GEM steel units entered the stock table -- check the input files")
    unit_df = pd.DataFrame(used)
    unit_df["removal_year"] = unit_df["removal_year"].astype("Int64")
    unit_df["start_year"] = unit_df["start_year"].astype("Int64")
    return unit_df, pd.DataFrame(log, columns=LOG_COLUMNS)


# ----------------------------------------------------------------------------------------------
# A_5e-2: stock
# ----------------------------------------------------------------------------------------------
def alive_matrix(units: pd.DataFrame, years: list[int]) -> np.ndarray:
    """(n_units, n_years) boolean: the unit's capacity is in the stock at the end of that year."""
    yrs = np.asarray(years)[None, :]
    start = units["start_year"].to_numpy(dtype=int)[:, None]
    removal = units["removal_year"].fillna(NO_REMOVAL).to_numpy(dtype=int)[:, None]
    return (start <= yrs) & (removal > yrs)


def country_stock(units: pd.DataFrame, years: list[int]) -> pd.DataFrame:
    """Year-end capacity stock in Mt per country and technology (BOF, EAF_IF, combined).

    Columns: country, technology, Year, capacity_mt, of_which_mothballed_undated_mt.
    """
    alive = alive_matrix(units, years)
    group = units["technology"].map(TECHNOLOGY_GROUP).to_numpy()
    capacity = units["capacity_mt"].to_numpy(dtype=float)[:, None]
    undated = units["mothballed_undated"].to_numpy(dtype=float)[:, None]
    countries = units["country"].to_numpy()

    measures = {
        "capacity_mt": capacity,
        "of_which_mothballed_undated_mt": capacity * undated,
    }
    all_countries = sorted(set(countries))
    frames = []
    for technology in STOCK_TECHNOLOGIES:
        mask = np.ones(len(units), dtype=bool) if technology == "combined" else group == technology
        per_measure = []
        for column, weights in measures.items():
            stock = pd.DataFrame(alive[mask] * weights[mask], columns=years)
            per_measure.append(
                stock.groupby(countries[mask])
                .sum()
                .reindex(all_countries, fill_value=0.0)
                .rename_axis("country")
                .reset_index()
                .melt(id_vars="country", var_name="Year", value_name=column)
            )
        merged = per_measure[0].merge(per_measure[1], on=["country", "Year"])
        merged["technology"] = technology
        frames.append(merged)
    out = pd.concat(frames, ignore_index=True)
    out["Year"] = out["Year"].astype(int)
    return out[["country", "technology", "Year", "capacity_mt", "of_which_mothballed_undated_mt"]]


def map_country_names(names: list[str], region_map_file: str | Path) -> pd.DataFrame:
    """GEM country name -> iso3 / RegionCode / configured extra region columns (alias map)."""
    region_df = utils.load_and_clean_region_map(region_map_file)
    alias = utils.create_region_alias_map(region_df, clean_names=True)
    extra = list(utils.get_config().get("additional_region_columns", {}).keys())
    cols = ["country", "iso3", "RegionCode"] + [c for c in extra if c in alias.columns]
    alias = alias[cols].drop_duplicates(subset=["country"])
    frame = pd.DataFrame({"gem_country": sorted(set(names))})
    frame["country"] = frame["gem_country"].apply(utils.clean_string)
    mapped = frame.merge(alias, on="country", how="left")
    unmatched = mapped.loc[mapped["iso3"].isna(), "gem_country"].tolist()
    if unmatched:
        raise ValueError(f"GEM countries without a region mapping: {unmatched}")
    return mapped.drop(columns="country").rename(columns={"gem_country": "country"})


def build_iso3_stock(
    units: pd.DataFrame, region_map_file: str | Path, years: Optional[list[int]] = None
) -> pd.DataFrame:
    """Country stock with region codes attached (iso3, RegionCode, ATLAS_CODE, ...)."""
    if years is None:
        cfg = gem_config().get("years", {})
        years = list(range(int(cfg.get("start", 1990)), int(cfg.get("end", 2025)) + 1))
    stock = country_stock(units, years)
    mapping = map_country_names(list(stock["country"].unique()), region_map_file)
    return stock.merge(mapping, on="country", how="left").sort_values(
        ["iso3", "technology", "Year"], ignore_index=True
    )


# ----------------------------------------------------------------------------------------------
# A_5e-3: regional levels and growth
# ----------------------------------------------------------------------------------------------
def regional_levels(iso3_stock: pd.DataFrame, region_type: str) -> pd.DataFrame:
    """Sum the ISO3 stock to the region column of ``region_type``."""
    region_col = get_region_column(region_type)
    levels = (
        iso3_stock.dropna(subset=[region_col])
        .groupby([region_col, "technology", "Year"], as_index=False)[
            ["capacity_mt", "of_which_mothballed_undated_mt"]
        ]
        .sum()
        .rename(columns={region_col: "region"})
    )
    return levels.sort_values(["region", "technology", "Year"], ignore_index=True)


# ----------------------------------------------------------------------------------------------
# Rule entry points (each returns the main output path, or None on failure)
# ----------------------------------------------------------------------------------------------
def process_gem_units(
    steel_unit_file: str, plant_file: str, output_units: str, output_log: str, verbose: bool = True
) -> Optional[str]:
    """A_5e-1: raw GEM workbooks -> unit table + log."""
    try:
        if verbose:
            print(">>> A_5e: GEM steel-making units")
            print(f"    Steel unit file: {steel_unit_file}")
            print(f"    Plant file: {plant_file}")
        units, log = build_unit_table(steel_unit_file, plant_file)
        write_parquet(units, output_units)
        write_parquet(log, output_log)
        if verbose:
            print(
                f"    Units in stock table: {len(units):,} ({units['capacity_mt'].sum():.0f} Mt nominal)"
            )
            print(log["reason"].value_counts().to_string())
            print(f"    Saved: {output_units}")
            print(f"    Saved: {output_log}")
        return str(output_units)
    except Exception as e:
        print(f"    Error building GEM unit table: {e}")
        traceback.print_exc()
        return None


def process_gem_capacity_iso3(
    units_file: str, region_map_file: str, output_iso3: str, verbose: bool = True
) -> Optional[str]:
    """A_5e-2: unit table -> ISO3-level stock."""
    try:
        if verbose:
            print(">>> A_5e: GEM capacity stock (ISO3 level)")
        stock = build_iso3_stock(pd.read_parquet(units_file), region_map_file)
        write_parquet(stock, output_iso3)
        if verbose:
            last = stock[stock["Year"] == stock["Year"].max()]
            world = last.groupby("technology")["capacity_mt"].sum().round(0).to_dict()
            print(f"    {stock['iso3'].nunique()} countries, world {stock['Year'].max()}: {world}")
            print(f"    Saved: {output_iso3}")
        return str(output_iso3)
    except Exception as e:
        print(f"    Error building GEM ISO3 stock: {e}")
        traceback.print_exc()
        return None


def aggregate_gem_capacity_to_regional(
    iso3_file: str,
    output_levels: str,
    output_yearly: str,
    output_rolling: str,
    region_type: str = "REMIND",
    verbose: bool = True,
) -> Optional[str]:
    """A_5e-3: ISO3 stock -> regional levels + yearly + rolling 5-year growth tables."""
    try:
        if verbose:
            print(f">>> A_5e: GEM capacity ({region_type} regions)")
        levels = regional_levels(pd.read_parquet(iso3_file), region_type)
        yearly, rolling = growth_tables(levels)
        write_parquet(levels, output_levels)
        write_parquet(yearly, output_yearly)
        write_parquet(rolling, output_rolling)
        if verbose:
            print(f"    Regions: {levels['region'].nunique()}, rows: {len(levels):,}")
            print(f"    Saved: {output_levels}")
            print(f"    Saved: {output_yearly}")
            print(f"    Saved: {output_rolling}")
        return str(output_levels)
    except Exception as e:
        print(f"    Error aggregating GEM capacity: {e}")
        traceback.print_exc()
        return None
