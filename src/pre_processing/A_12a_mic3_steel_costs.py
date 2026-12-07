"""Production-weighted steel production costs from MIC3 industrial-model (FORECAST) output.

This is Stage A_12a of the ATLAS-Trade data pipeline. MIC3 reports, per European country and
scenario, a production cost for two product groups (EUR/t):
    Raw steel|Production Cost        - primary steel (BF-BOF, DRI-NG-EAF, and their CCS variants)
    Secondary steel|Production Cost  - scrap-based EAF (Secondary EAF, Secondary EAF-CCS)
and production volumes per detailed route (Mt/year). This stage sums the route volumes into the
two product groups and computes
    total_cost = sum(cost_g * production_g) / sum(production_g)
per country, and the same production-weighted mean across all reported countries (REMIND region
EUR). Empty production cells in the MIC3 file mean "route not used" and are treated as zero.

Inputs are the two IAMC-style wide workbooks (model, scenario, region, variable, unit, <years>):
    steel_production_cost.xlsx
    steel_production.xlsx
read from config.paths.MIC3_INPUT unless --input-dir is given.

MIC3 costs are partial (confirmed by FORECAST: e.g. scrap is not included), so their absolute level
is not comparable with full-cost sources such as Steel-IQ. They are used only as differences:
build_track_deltas() turns the region table into additive EUR/t shifts per (track, A_11d route
group, fit year), which A_11d adds uniformly to all Steel-IQ plants in the MIC3 regions (parallel
shift) to build the mic3_* scenario tracks (config.yaml `mic3:`). The route group selects the MIC3
cost: combined <- total, fossil_unabated <- raw, scrap_eaf <- secondary. With anchor year a
(MIC3 2025 <-> Steel-IQ "baseline" 2026 curve):
    trend: true   delta(t) = cost_scen(t) - cost_base(a)
    trend: false  delta(t) = cost_scen(t) - cost_base(t)

Uses Approach B: loads config.yaml directly in the script.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from config import paths as P  # noqa: E402

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

MIC3_CONFIG = CONFIG.get("mic3", {})
FIT_YEARS: list[str] = ["baseline"] + [
    str(y) for y in CONFIG.get("steel_iq", {}).get("projection", {}).get("years", [])
]
# --- PATH SETUP END ---

COST_FILE = "steel_production_cost.xlsx"
PRODUCTION_FILE = "steel_production.xlsx"
OUTPUT_DIR = P.PROCESSED_DATA / "A_12_mic3"
DELTAS_FILE = "A_12a_mic3_steel_cost_deltas.csv"

# MIC3 detailed route -> cost product group
ROUTE_GROUP = {
    "BF-BOF": "raw",
    "BF-BOF-CCS": "raw",
    "DRI-NG-EAF": "raw",
    "DRI-NG-EAF-CCS": "raw",
    "Secondary EAF": "secondary",
    "Secondary EAF-CCS": "secondary",
}
COST_GROUP = {"Raw steel": "raw", "Secondary steel": "secondary"}

# MIC3 uses ISO2 (with the EU-style aliases EL/UK possible)
ISO2_TO_ISO3 = {
    "AT": "AUT",
    "BE": "BEL",
    "BG": "BGR",
    "CY": "CYP",
    "CZ": "CZE",
    "DE": "DEU",
    "DK": "DNK",
    "EE": "EST",
    "EL": "GRC",
    "GR": "GRC",
    "ES": "ESP",
    "FI": "FIN",
    "FR": "FRA",
    "GB": "GBR",
    "UK": "GBR",
    "HR": "HRV",
    "HU": "HUN",
    "IE": "IRL",
    "IT": "ITA",
    "LT": "LTU",
    "LU": "LUX",
    "LV": "LVA",
    "MT": "MLT",
    "NL": "NLD",
    "PL": "POL",
    "PT": "PRT",
    "RO": "ROU",
    "SE": "SWE",
    "SI": "SVN",
    "SK": "SVK",
    "NO": "NOR",
    "CH": "CHE",
    "IS": "ISL",
}

DEFAULT_SCENARIO_LABELS = {"1": "baseline", "2": "policy"}


def _read_iamc(path: Path) -> pd.DataFrame:
    """Read an IAMC wide workbook into long format (scenario, region, variable, year, value)."""
    df = pd.read_excel(path)
    df.columns = [str(c) for c in df.columns]
    year_cols = [c for c in df.columns if c.isdigit()]
    long = df.melt(
        id_vars=["model", "scenario", "region", "variable", "unit"],
        value_vars=year_cols,
        var_name="year",
        value_name="value",
    )
    long["year"] = long["year"].astype(int)
    long["scenario"] = long["scenario"].astype(str)
    long["item"] = long["variable"].str.split("|").str[0].str.strip()
    return long


def _check_units(df: pd.DataFrame, expected: str, name: str) -> None:
    units = set(df["unit"].dropna().unique())
    if units != {expected}:
        raise ValueError(f"{name}: expected unit {expected!r}, found {sorted(units)}")


def _map_iso3(regions: pd.Series) -> pd.Series:
    unknown = sorted(set(regions) - set(ISO2_TO_ISO3))
    if unknown:
        raise ValueError(f"Unmapped MIC3 region codes: {unknown}")
    return regions.map(ISO2_TO_ISO3)


def build_tables(
    input_dir: Path, scenario_labels: dict[str, str]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (route_detail, country, region) tables."""
    cost = _read_iamc(input_dir / COST_FILE)
    prod = _read_iamc(input_dir / PRODUCTION_FILE)
    _check_units(cost, "EUR/t", COST_FILE)
    _check_units(prod, "Mt/year", PRODUCTION_FILE)

    unknown_routes = sorted(set(prod["item"]) - set(ROUTE_GROUP))
    unknown_cost = sorted(set(cost["item"]) - set(COST_GROUP))
    if unknown_routes or unknown_cost:
        raise ValueError(f"Unmapped MIC3 items: routes={unknown_routes}, costs={unknown_cost}")

    for df in (cost, prod):
        df["scenario_label"] = df["scenario"].map(scenario_labels).fillna(df["scenario"])
        df["iso3"] = _map_iso3(df["region"])

    keys = ["model", "scenario", "scenario_label", "iso3", "year"]

    # Route detail (empty = route not used)
    prod["production_Mt"] = prod["value"].fillna(0.0)
    prod["group"] = prod["item"].map(ROUTE_GROUP)
    route_detail = prod[keys + ["item", "group", "production_Mt"]].rename(columns={"item": "route"})

    # Production per product group, joined with its cost
    prod_g = prod.groupby(keys + ["group"], as_index=False)["production_Mt"].sum()
    cost["group"] = cost["item"].map(COST_GROUP)
    cost_g = cost[keys + ["group", "value"]].rename(columns={"value": "cost_eur_per_t"})
    grp = prod_g.merge(cost_g, on=keys + ["group"], how="outer")
    grp["production_Mt"] = grp["production_Mt"].fillna(0.0)

    missing = grp[(grp["production_Mt"] > 0) & grp["cost_eur_per_t"].isna()]
    if not missing.empty:
        raise ValueError(f"Production without cost:\n{missing.to_string()}")
    orphan_cost = grp[(grp["production_Mt"] == 0) & grp["cost_eur_per_t"].notna()]
    if not orphan_cost.empty:
        print(f"  Note: {len(orphan_cost)} cost entries without production (ignored in weights).")

    grp["cost_x_prod"] = grp["cost_eur_per_t"].fillna(0.0) * grp["production_Mt"]

    # Country table: wide by group + total
    wide = grp.pivot_table(
        index=keys, columns="group", values=["production_Mt", "cost_eur_per_t"], aggfunc="sum"
    )
    country = pd.DataFrame(index=wide.index)
    for g in ("raw", "secondary"):
        country[f"production_{g}_Mt"] = wide.get(("production_Mt", g), 0.0).fillna(0.0)
        cost_col = wide.get(("cost_eur_per_t", g))
        country[f"cost_{g}_eur_per_t"] = cost_col.where(country[f"production_{g}_Mt"] > 0)
    tot = grp.groupby(keys)[["cost_x_prod", "production_Mt"]].sum()
    country["production_total_Mt"] = tot["production_Mt"]
    country["cost_total_eur_per_t"] = tot["cost_x_prod"] / tot["production_Mt"].where(
        tot["production_Mt"] > 0
    )
    country["secondary_share"] = country["production_secondary_Mt"] / country[
        "production_total_Mt"
    ].where(country["production_total_Mt"] > 0)
    country = country.reset_index()

    region_map = pd.read_csv(P.REGION_MAP_RAW, usecols=["iso3", "RegionCode"])
    country = country.merge(region_map, on="iso3", how="left").rename(
        columns={"RegionCode": "remind_region"}
    )
    for df in (route_detail, grp):
        df["remind_region"] = df["iso3"].map(region_map.set_index("iso3")["RegionCode"])

    # Region table: production-weighted means across countries
    rkeys = ["model", "scenario", "scenario_label", "remind_region", "year"]
    rg = grp.groupby(rkeys + ["group"])[["cost_x_prod", "production_Mt"]].sum()
    rg["cost"] = rg["cost_x_prod"] / rg["production_Mt"]
    region = rg["cost"].unstack("group").add_prefix("cost_").add_suffix("_eur_per_t")
    region = region.join(
        rg["production_Mt"].unstack("group").add_prefix("production_").add_suffix("_Mt")
    )
    rt = grp.groupby(rkeys)[["cost_x_prod", "production_Mt"]].sum()
    region["production_total_Mt"] = rt["production_Mt"]
    region["cost_total_eur_per_t"] = rt["cost_x_prod"] / rt["production_Mt"]
    region["secondary_share"] = region["production_secondary_Mt"] / region["production_total_Mt"]
    region["n_countries"] = country[country["production_total_Mt"] > 0].groupby(rkeys).size()
    region = region.reset_index()

    return route_detail, country, region


def build_track_deltas(region: pd.DataFrame, mic3_cfg: dict, fit_years: list[str]) -> pd.DataFrame:
    """Additive EUR/t shifts per (track, remind_region, A_11d route group, fit year).

    `region` is the build_tables() region table. Fit year "baseline" (Steel-IQ 2026) uses the
    MIC3 anchor year; every other fit year uses the same MIC3 year. A missing year raises.
    """
    anchor = int(mic3_cfg["anchor_year"])
    base_label = mic3_cfg["baseline_label"]
    route_group_cost = mic3_cfg["route_group_cost"]
    regions = mic3_cfg["regions"]

    costs = region[region["remind_region"].isin(regions)].set_index(
        ["scenario_label", "remind_region", "year"]
    )
    rows = []
    for track, spec in mic3_cfg["tracks"].items():
        scen, trend = spec["scenario"], bool(spec["trend"])
        for reg in regions:
            for fit_year in fit_years:
                year = anchor if fit_year == "baseline" else int(fit_year)
                ref_year = anchor if trend else year
                for route_group, cost in route_group_cost.items():
                    col = f"cost_{cost}_eur_per_t"
                    try:
                        scen_cost = costs.loc[(scen, reg, year), col]
                        base_cost = costs.loc[(base_label, reg, ref_year), col]
                    except KeyError as err:
                        raise KeyError(
                            f"MIC3 data missing for track {track}: {err} (scenario {scen!r}/"
                            f"{base_label!r}, region {reg}, year {year}/{ref_year})"
                        ) from None
                    if pd.isna(scen_cost) or pd.isna(base_cost):
                        raise ValueError(f"MIC3 {col} is NaN for track {track}, {reg}, {year}")
                    rows.append(
                        {
                            "track": track,
                            "remind_region": reg,
                            "route_group": route_group,
                            "fit_year": fit_year,
                            "mic3_year": year,
                            "trend": trend,
                            "delta_eur_per_t": float(scen_cost - base_cost),
                        }
                    )
    deltas = pd.DataFrame(rows)

    # A track built on the baseline scenario must not move the anchor (baseline) curve.
    at_anchor = deltas[deltas["fit_year"] == "baseline"]
    base_tracks = [t for t, s in mic3_cfg["tracks"].items() if s["scenario"] == base_label]
    nonzero = at_anchor[
        at_anchor["track"].isin(base_tracks) & (at_anchor["delta_eur_per_t"].abs() > 1e-9)
    ]
    if not nonzero.empty:
        raise ValueError(f"Baseline tracks shift the anchor curve:\n{nonzero.to_string()}")
    return deltas


def main(argv: list[str] | None = None) -> None:
    default_input = P.MIC3_INPUT / MIC3_CONFIG.get("input_set", "")
    default_labels = MIC3_CONFIG.get("scenario_labels", DEFAULT_SCENARIO_LABELS)
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=default_input,
        help=f"Folder with {COST_FILE} and {PRODUCTION_FILE} (default: {default_input})",
    )
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument(
        "--scenario-labels",
        default=",".join(f"{k}={v}" for k, v in default_labels.items()),
        help="Comma-separated MIC3 scenario id=label pairs (default: from config.yaml mic3.scenario_labels)",
    )
    args = parser.parse_args(argv)
    labels = dict(pair.split("=", 1) for pair in args.scenario_labels.split(",") if pair)

    print(f"A_12a: reading MIC3 steel output from {args.input_dir}")
    route_detail, country, region = build_tables(args.input_dir, labels)
    deltas = build_track_deltas(region, MIC3_CONFIG, FIT_YEARS)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "A_12a_mic3_steel_costs_route_detail.csv": route_detail,
        "A_12a_mic3_steel_costs_country.csv": country,
        "A_12a_mic3_steel_costs_region.csv": region,
        DELTAS_FILE: deltas,
    }
    for name, df in outputs.items():
        df.to_csv(args.output_dir / name, index=False)
        print(f"  wrote {args.output_dir / name} ({len(df)} rows)")

    summary = region.pivot_table(
        index="year", columns=["remind_region", "scenario_label"], values="cost_total_eur_per_t"
    )
    print("\nProduction-weighted total steel cost (EUR/t):")
    print(summary.round(1).to_string())
    print("\nSteel-IQ cost shifts per track (EUR/t):")
    print(
        deltas.pivot_table(
            index="fit_year", columns=["track", "route_group"], values="delta_eur_per_t", sort=False
        )
        .round(1)
        .to_string()
    )


if __name__ == "__main__":
    main()
