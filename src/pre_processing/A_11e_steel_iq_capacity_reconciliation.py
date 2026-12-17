# ============================================================================
# A_11e: Country-level capacity reconciliation of the Steel-iq plant ladder
# ============================================================================
"""Per-country (iso3) reconciliation of Steel-iq plant capacity against observed production and
the OECD / GEM capacity data. Runs between A_11a and A_11d; A_11d multiplies every plant's
capacity by the `plant_factor` written here before it builds and fits its ladders (config
`steel_iq.projection.capacity_basis.baseline_adjustment: country_reconciliation`).

Steel-iq misses capacity in some countries (e.g. Pakistan's induction-furnace mills; Colombia and
Ecuador have no plant at all) and overstates it in others (Venezuela's idle plant, Ukraine's
pre-war capacity). Inputs per country c:

- P_c  max WorldSteel crude-steel production over `production_years` (A_4 iso3 rows only);
- S_c  Steel-iq capacity in the `reference_scenario` ladder of the A_11a combined CSV;
- O_c  max OECD capacity from the first of `production_years` to its latest year (A_5f);
- G_c  max GEM `combined` capacity over the same window (A_5e). The window starts with P_c's, so
       a country whose capacity has been falling is judged against what stood in the production
       years, and one that is still building keeps its latest capacity;
- N_c  GEM capacity of operating units that started in the last `new_unit_years` years (A_5e
       units; GEM country names are mapped to iso3 through the A_5e iso3 table).

Effective capacity K_c (u_ref, u_max, u_min from config):

- under-reported, S_c < P_c/u_max:  K_c = max(P_c/u_max, min(max(O_c, G_c), P_c/u_ref))
  OECD/GEM may raise capacity, but not above P_c/u_ref; production alone guarantees P_c/u_max.
- idle, S_c > P_c/u_min:            K_c = min(S_c, P_c/u_ref + N_c)
  OECD/GEM never raise an idle country; newly commissioned units (which cannot show in the
  production years yet) are added on top of the production-implied capacity.
  With `idle_rule: keep` (or for the iso3 in `keep_steel_iq_iso3`) an idle country is only
  flagged and keeps K_c = S_c, i.e. capacity is then only ever raised, never cut.
- manual share (`steel_iq_share_iso3`, e.g. {SYR: 0.5}): K_c = share * S_c, overriding the rule.
- no_production_data (plants but no WorldSteel row): K_c = S_c.
- otherwise ("ok"):                 K_c = S_c.

Applying K_c to the ladder (cost distribution kept, no plant cut from the merit order):

- countries with plants: every plant of c is scaled by f_c = K_c / S_c (stretch or squeeze);
- countries without plants but K_c > 0: their sum A_r is spread over the region's whole ladder,
  every plant of region r multiplied by (1 + A_r / K_r), K_r = sum of K_c over the region's
  countries with plants. The region total is then exactly K_r + A_r.

  plant_factor(c, r) = f_c * (1 + A_r / K_r)

The factors are fixed from the reference ladder and applied by A_11d to every scenario and year.
Outputs per region type: a per-country table (incl. plant_factor, read by A_11d) and a per-region
summary (S, K, utilisation before / after for each production year).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

CAPACITY_CONFIG: dict = CONFIG["steel_iq"]["projection"].get("capacity_basis", {})
RECON_CONFIG: dict = CAPACITY_CONFIG.get("country_reconciliation", {})

# region column of the A_11a CSV / of the A_4, OECD and GEM iso3 tables
PLANT_REGION_COL = {"ATLAS": "ATLAS_CODE", "REMIND": "remind_region"}
DATA_REGION_COL = {"ATLAS": "ATLAS_CODE", "REMIND": "RegionCode"}

FLAG_UNDER, FLAG_IDLE, FLAG_OK, FLAG_NO_DATA = "under", "idle", "ok", "no_production_data"
_TOL = 1e-9


def _cfg(key: str, default):
    return RECON_CONFIG.get(key, default)


def _iso3_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Country rows only: a three-letter upper-case iso3 (drops aggregates / unmapped rows)."""
    iso = df["iso3"].astype("string")
    return df[iso.str.fullmatch(r"[A-Z]{3}").fillna(False).to_numpy()]


def reference_capacity(plants: pd.DataFrame, region_type: str) -> pd.DataFrame:
    """S_c (Mt) and region per iso3 from the reference scenario's plants."""
    region_col = PLANT_REGION_COL[region_type]
    scenario = _cfg("reference_scenario", "baseline_2026")
    mode = f"steel-iq_{scenario}"
    ref = plants[plants["mode"] == mode].copy()
    if ref.empty:
        raise ValueError(f"A_11e: reference mode {mode!r} not found in the A_11a input")
    years = sorted(pd.to_numeric(ref["year"], errors="coerce").dropna().unique())
    ref_year = _cfg("reference_year", None)
    if ref_year is not None and int(ref_year) not in years:
        raise ValueError(f"A_11e: {mode} is year {years}, config reference_year is {ref_year}")
    ref["capacity_kt_y"] = pd.to_numeric(ref["capacity_kt_y"], errors="coerce").fillna(0.0)
    if ref["iso3"].isna().any():
        print(
            f"[WARN] A_11e: {int(ref['iso3'].isna().sum())} {mode} plant rows without iso3 (ignored)"
        )
    ref = ref.dropna(subset=["iso3"])
    regions = ref.groupby("iso3")[region_col].nunique()
    if (regions > 1).any():
        raise ValueError(
            f"A_11e: iso3 in several {region_col}: {sorted(regions[regions > 1].index)}"
        )
    out = ref.groupby("iso3").agg(region=(region_col, "first"), S_Mt=("capacity_kt_y", "sum"))
    out["S_Mt"] /= 1000.0
    out["region"] = out["region"].astype(str)
    return out


def gem_new_capacity(units: pd.DataFrame, gem_iso3: pd.DataFrame, latest_year: int) -> pd.Series:
    """N_c: capacity of operating GEM units started in the last `new_unit_years` years (Mt)."""
    n_years = int(_cfg("new_unit_years", 2))
    name_to_iso3 = (
        gem_iso3.dropna(subset=["iso3"]).drop_duplicates("country").set_index("country")["iso3"]
    )
    units = units.assign(iso3=units["country"].map(name_to_iso3))
    unmatched = sorted(units.loc[units["iso3"].isna(), "country"].astype(str).unique())
    if unmatched:
        print(f"[WARN] A_11e: GEM unit countries without iso3 (left out of N_c): {unmatched}")
    start = pd.to_numeric(units["start_year"], errors="coerce")
    new = units[
        units["status"].astype(str).str.startswith("operating")
        & (start >= latest_year - n_years + 1)
        & units["iso3"].notna()
    ]
    return new.groupby("iso3")["capacity_mt"].sum()


def _rule(
    P: float,
    S: float,
    ext: float,
    new: float,
    u_ref: float,
    u_max: float,
    u_min: float,
    squeeze_idle: bool = True,
):
    """(flag, K_c). With squeeze_idle False an idle country is flagged but keeps S_c."""
    if not np.isfinite(P):
        return (FLAG_NO_DATA, S) if S > 0 else (FLAG_OK, 0.0)
    if S < P / u_max - _TOL:
        return FLAG_UNDER, max(P / u_max, min(ext, P / u_ref))
    if S > P / u_min + _TOL:
        return FLAG_IDLE, (min(S, P / u_ref + new) if squeeze_idle else S)
    return FLAG_OK, S


def reconcile_capacity(
    plants: pd.DataFrame,
    worldsteel_iso3: pd.DataFrame,
    oecd_iso3: pd.DataFrame,
    gem_iso3: pd.DataFrame,
    gem_units: pd.DataFrame,
    region_type: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per-country table (with plant_factor) and per-region summary for one region type."""
    data_region_col = DATA_REGION_COL[region_type]
    u_ref, u_max, u_min = (
        float(_cfg(k, d)) for k, d in (("u_ref", 0.78), ("u_max", 0.95), ("u_min", 0.50))
    )
    years = [int(y) for y in _cfg("production_years", [2022, 2023, 2024])]
    category = CAPACITY_CONFIG.get("worldsteel_category", "P01_crude")

    ref = reference_capacity(plants, region_type)

    ws = _iso3_rows(worldsteel_iso3)
    if "category" in ws.columns:
        ws = ws[ws["category"] == category]
    ws = ws[ws["Year"].isin(years)]
    prod = ws.groupby(["iso3", "Year"])["quantity"].sum().unstack("Year") / 1000.0  # kt -> Mt
    P = prod.max(axis=1)

    oecd = _iso3_rows(oecd_iso3)
    if "technology" in oecd.columns:
        oecd = oecd[oecd["technology"] == "combined"]
    oecd_cap = (
        oecd[oecd["Year"] >= min(years)]
        .groupby(["iso3", "Year"])["capacity_mt"]
        .sum()
        .groupby("iso3")
        .max()
    )

    gem = _iso3_rows(gem_iso3)
    gem = gem[gem["technology"] == "combined"]
    gem_year = int(gem["Year"].max())
    G = (
        gem[gem["Year"] >= min(years)]
        .groupby(["iso3", "Year"])["capacity_mt"]
        .sum()
        .groupby("iso3")
        .max()
    )
    N = gem_new_capacity(gem_units, gem_iso3, gem_year)
    new_from = gem_year - int(_cfg("new_unit_years", 2)) + 1
    print(
        f"[A_11e] {region_type}: P max {years}, OECD/GEM max {min(years)}-latest, new units >= {new_from}"
    )

    # region per iso3: the plants' own region first, then WorldSteel, OECD, GEM
    region = ref["region"].copy()
    for src in (ws, oecd, gem):
        extra = (
            src.dropna(subset=[data_region_col])
            .drop_duplicates("iso3")
            .set_index("iso3")[data_region_col]
        )
        region = region.combine_first(extra.astype(str))

    iso3 = ref.index.union(P.dropna().index)
    t = pd.DataFrame(index=pd.Index(iso3, name="iso3"))
    t["region"] = region.reindex(iso3)
    t["P_Mt"] = P.reindex(iso3)
    t["S_Mt"] = ref["S_Mt"].reindex(iso3).fillna(0.0)
    t["O_Mt"] = oecd_cap.reindex(iso3).fillna(0.0)
    t["G_Mt"] = G.reindex(iso3).fillna(0.0)
    t["N_Mt"] = N.reindex(iso3).fillna(0.0)
    no_region = t["region"].isna()
    if no_region.any():
        print(f"[WARN] A_11e {region_type}: no region for {sorted(t.index[no_region])} (dropped)")
        t = t[~no_region]

    idle_rule = _cfg("idle_rule", "squeeze")
    if idle_rule not in ("squeeze", "keep"):
        raise ValueError(
            f"country_reconciliation.idle_rule must be 'squeeze' or 'keep', got {idle_rule!r}"
        )
    keep = {str(c) for c in (_cfg("keep_steel_iq_iso3", []) or [])}
    flags = [
        _rule(
            r.P_Mt,
            r.S_Mt,
            max(r.O_Mt, r.G_Mt),
            r.N_Mt,
            u_ref,
            u_max,
            u_min,
            squeeze_idle=idle_rule == "squeeze" and r.Index not in keep,
        )
        for r in t.itertuples()
    ]
    t["flag"] = [f for f, _ in flags]
    t["K_Mt"] = [k for _, k in flags]
    share = {str(k): float(v) for k, v in (_cfg("steel_iq_share_iso3", {}) or {}).items()}
    t["manual_share"] = pd.Series(share, dtype=float).reindex(t.index)
    has_share = t["manual_share"].notna() & (t["S_Mt"] > 0)
    t.loc[has_share, "K_Mt"] = t.loc[has_share, "manual_share"] * t.loc[has_share, "S_Mt"]
    unused = sorted(set(share) - set(t.index[has_share]))
    if unused:
        print(f"[WARN] A_11e {region_type}: steel_iq_share_iso3 without Steel-iq plants: {unused}")
    has_plants = t["S_Mt"] > 0
    t["country_factor"] = (t["K_Mt"] / t["S_Mt"]).where(has_plants)

    # countries without plants: spread their K over the whole ladder of the region
    plant_regions = set(t.loc[has_plants, "region"])
    orphan = ~has_plants & (t["K_Mt"] > 0) & ~t["region"].isin(plant_regions)
    if orphan.any():
        print(
            f"[WARN] A_11e {region_type}: capacity without any Steel-iq plant in its region, not "
            f"added: {t.loc[orphan, ['region', 'K_Mt']].round(3).to_dict('index')}"
        )
    A = t[~has_plants & ~orphan].groupby("region")["K_Mt"].sum()
    K_plants = t[has_plants].groupby("region")["K_Mt"].sum()
    region_add = (
        1.0 + A.reindex(K_plants.index).fillna(0.0) / K_plants.where(K_plants > 0)
    ).fillna(1.0)
    t["region_addition_factor"] = t["region"].map(region_add).where(has_plants)
    t["plant_factor"] = t["country_factor"] * t["region_addition_factor"]
    t["added_to_region"] = ~has_plants & ~orphan & (t["K_Mt"] > 0)

    for y in years:
        t[f"production_{y}_Mt"] = prod[y].reindex(t.index) if y in prod.columns else np.nan
    t = t.reset_index()
    t.insert(0, "region_type", region_type)
    t = t.sort_values(["region", "iso3"]).reset_index(drop=True)

    regions = summarise_regions(t, years, region_add)
    _print_summary(t, regions, region_type)
    return t, regions


def summarise_regions(t: pd.DataFrame, years: list[int], region_add: pd.Series) -> pd.DataFrame:
    """S, K (incl. added capacity), number of countries per flag and utilisation before/after."""
    g = t.groupby("region")
    s = pd.DataFrame(
        {
            "S_Mt": g["S_Mt"].sum(),
            "K_plants_Mt": t[t["S_Mt"] > 0].groupby("region")["K_Mt"].sum(),
            "A_added_Mt": t[t["added_to_region"]].groupby("region")["K_Mt"].sum(),
            "P_Mt": g["P_Mt"].sum(min_count=1),
        }
    ).fillna({"K_plants_Mt": 0.0, "A_added_Mt": 0.0})
    s["K_Mt"] = s["K_plants_Mt"] * s.index.map(region_add).fillna(1.0)
    s["factor"] = (s["K_Mt"] / s["S_Mt"]).where(s["S_Mt"] > 0)
    for flag in (FLAG_UNDER, FLAG_IDLE, FLAG_NO_DATA):
        s[f"n_{flag}"] = (
            t[t["flag"] == flag].groupby("region").size().reindex(s.index).fillna(0).astype(int)
        )
    for y in years:
        p = g[f"production_{y}_Mt"].sum(min_count=1)
        s[f"util_{y}_before"] = (p / s["S_Mt"]).where(s["S_Mt"] > 0)
        s[f"util_{y}_after"] = (p / s["K_Mt"]).where(s["K_Mt"] > 0)
    s = s.reset_index().rename(columns={"index": "region"})
    s.insert(0, "region_type", t["region_type"].iloc[0])
    return s


def _print_summary(t: pd.DataFrame, s: pd.DataFrame, region_type: str) -> None:
    changed = t[(t["flag"] != FLAG_OK) | t["added_to_region"]]
    cols = [
        "region",
        "iso3",
        "P_Mt",
        "S_Mt",
        "O_Mt",
        "G_Mt",
        "N_Mt",
        "flag",
        "K_Mt",
        "plant_factor",
    ]
    with pd.option_context("display.width", 200, "display.max_rows", 500):
        print(f"\n[A_11e] {region_type}: countries changed ({len(changed)})")
        print(changed[cols].round(3).to_string(index=False))
        util = [c for c in s.columns if c.startswith("util_")]
        print(f"\n[A_11e] {region_type}: regions")
        print(
            s[["region", "S_Mt", "K_Mt", "A_added_Mt", "factor", *util]]
            .round(3)
            .to_string(index=False)
        )
        tot = s[["S_Mt", "K_Mt"]].sum()
        print(f"[A_11e] {region_type}: total S {tot['S_Mt']:.1f} Mt -> K {tot['K_Mt']:.1f} Mt")


def process_capacity_reconciliation(
    plants_csv: Path,
    worldsteel_iso3: Path,
    oecd_iso3: Path,
    gem_iso3: Path,
    gem_units: Path,
    countries_output: Path,
    regions_output: Path,
    region_type: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    region_col = PLANT_REGION_COL[region_type]
    plants = pd.read_csv(plants_csv, usecols=["mode", region_col, "iso3", "capacity_kt_y", "year"])
    countries, regions = reconcile_capacity(
        plants,
        pd.read_parquet(worldsteel_iso3),
        pd.read_parquet(oecd_iso3),
        pd.read_parquet(gem_iso3),
        pd.read_parquet(gem_units),
        region_type,
    )
    for df, path in ((countries, countries_output), (regions, regions_output)):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False)
        print(f"Wrote {len(df):,} rows to {path}")
    return countries, regions


def load_plant_factors(path: Path, region_type: str) -> pd.DataFrame:
    """A_11e country table -> (region, iso3, plant_factor) for the countries with plants, plus
    the region addition factor for plants of countries missing from the reference ladder."""
    t = pd.read_parquet(path)
    if "region_type" in t.columns and set(t["region_type"]) != {region_type}:
        raise ValueError(f"A_11e table {path} is not for region type {region_type}")
    return t[t["plant_factor"].notna()][
        ["region", "iso3", "plant_factor", "region_addition_factor"]
    ]


def apply_plant_factors(rows: pd.DataFrame, factors: pd.DataFrame, region_col: str) -> pd.DataFrame:
    """Scale `capacity_kt_y` of every A_11a plant row by its country's plant_factor (all modes).
    Plants of a country absent from the reference ladder get only the region addition factor;
    regions absent from the table stay unchanged."""
    out = rows.copy()
    key = list(zip(out[region_col].astype(str), out["iso3"].astype(str)))
    by_country = dict(
        zip(
            zip(factors["region"].astype(str), factors["iso3"].astype(str)), factors["plant_factor"]
        )
    )
    by_region = factors.groupby("region")["region_addition_factor"].first().to_dict()
    factor = pd.Series([by_country.get(k, np.nan) for k in key], index=out.index)
    fallback = factor.isna()
    if fallback.any():
        regs = out.loc[fallback, region_col].astype(str)
        factor[fallback] = regs.map(by_region).fillna(1.0).to_numpy()
        missing = sorted(set(zip(regs, out.loc[fallback, "iso3"].astype(str))))
        print(
            f"[RECON] {int(fallback.sum())} plant rows without a country factor (region factor used): {missing[:20]}"
        )
    cap = pd.to_numeric(out["capacity_kt_y"], errors="coerce")
    out["capacity_kt_y"] = cap * factor
    if "cumulative_capacity_kt_y" in out.columns:
        out = out.drop(columns="cumulative_capacity_kt_y")  # stale after scaling
    return out
