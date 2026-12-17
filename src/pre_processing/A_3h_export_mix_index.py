"""
A_3h: export product-mix index per exporter region and year.

An exporter region's unit value (value / tonnes) mixes two things: *what* it ships
(product mix -- coated sheet vs rebar vs pig iron) and *at what price* it ships each
product. This stage separates the two at HS6 level, for exactly the product scope the
ATLAS-Trade model trades (A_3e's HS{chapter}_core), from the outlier-corrected A_3d2
iso3 x iso3 x HS6 flows. Only flows between different regions of the chosen region
type are used, matching the model's calibration (intra-region trade is not modelled).

Per (year, exporter region) it reports:

* Shift-share split (exact, no regression). With s_ik the exporter's tonnage share of
  product k, p_k the world price of k and p_w the world average price:
      uv_idx    = uv_i / p_w
      mix_idx   = sum_k s_ik * p_k / p_w        (own basket at world prices)
      price_idx = uv_idx / mix_idx               (own prices vs world, own basket)
  at HS6 level (*_hs6) and at the coarser category level (*_cat).
* Destination split of price_idx (chained after the product step, so mix_idx is
  unchanged). With p_kd the world price of k into destination region d:
      dest_idx      = sum_kd s_ikd * p_kd / sum_k s_ik * p_k   (destination mix)
      price_net_idx = uv_i / sum_kd s_ikd * p_kd                 (price net of destination)
      price_idx     = dest_idx * price_net_idx
  An exporter selling mostly into high-price markets gets dest_idx > 1 and a
  correspondingly lower price_net_idx. mix_dest_adj_uv_eur_per_t = uv / (mix * dest).
* Weighted fixed-effects regression on exporter-country x importer-country x HS6 cells:
      ln uv_odh = mu + g_o + d_h + z_d + e      (weights = tonnes)
  estimated by alternating projections. Country effects g_o are aggregated to regions
  (tonnage-weighted mean of g_o) and normalised so the tonnage-weighted mean region is 1:
  fe_all (all scope products) and fe_carbon (carbon-steel grades only).
* Grade tonnage shares (iron / carbon / stainless / alloy) and the mix-adjusted unit
  value uv_eur_per_t / mix_idx_hs6.

All indices are relative to the same year's inter-region world average, so they are
comparable across years without deflation.
"""

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import config.definitions as defs
from src import utils

# --- PATH SETUP END ---

A3D2_DIRNAME = "A_3d2_cross_country_corrected_trade"
A3D2_FILENAME_TEMPLATE = "A_3d2_cross_country_corrected_bilateral_trade_iso3_HS{hs}_Y{year}.parquet"

OUTPUT_COLUMNS = [
    "year",
    "region",
    "exports_t",
    "v_kusd",
    "v_keur",
    "uv_eur_per_t",
    "uv_idx",
    "mix_idx_hs6",
    "price_idx_hs6",
    "mix_idx_cat",
    "price_idx_cat",
    "mix_adj_uv_eur_per_t",
    "fe_all",
    "fe_carbon",
    "share_iron",
    "share_carbon",
    "share_stainless",
    "share_alloy",
    "n_hs6",
    "r2_fe_all",
    "r2_fe_carbon",
    # Destination split of price_idx (shift_share_dest); appended so existing columns keep
    # their position and values
    "dest_idx_hs6",
    "price_net_idx_hs6",
    "dest_idx_cat",
    "price_net_idx_cat",
    "mix_dest_adj_uv_eur_per_t",
]


# ---------------------------------------------------------
# Product scope, categories and grades
# ---------------------------------------------------------


def excluded_hs6_codes(config):
    """HS6 codes A_3e drops from HS{chapter}_core (a3e_hs_chapter_exclude_categories)."""
    products = config.get("worldsteel_products", {})
    codes = set()
    for subkey in config.get("a3e_hs_chapter_exclude_categories", []):
        codes.update(int(c) for c in products.get(subkey, []) if int(c) > 9999)
    return codes


def hs6_category_map(config, leaf_categories):
    """{HS6 code: category} for the configured leaf categories.

    Leaf names are subkeys of hs_to_worldsteel_map.individual (e.g. "rebar" ->
    worldsteel_products["P14_rebar"]); composites such as NA_flw are already expanded by
    utils.load_config(). Raises if a code would belong to two leaves, since the category
    mix index needs a partition.
    """
    individual = config["hs_to_worldsteel_map"]["individual"]
    products = config["worldsteel_products"]
    out = {}
    for leaf in leaf_categories:
        if leaf not in individual or individual[leaf] not in products:
            raise KeyError(
                f"Leaf category '{leaf}' not found in hs_to_worldsteel_map.individual/worldsteel_products"
            )
        for code in products[individual[leaf]]:
            code = int(code)
            if code <= 9999:
                continue  # HS2/HS4 entries (e.g. 7301) are not HS6 codes
            if code in out and out[code] != leaf:
                raise ValueError(f"HS6 {code} belongs to both '{out[code]}' and '{leaf}'")
            out[code] = leaf
    return out


def grade_of_hs6(k, grades):
    """Grade label per HS6 code from inclusive HS4 ranges; everything else is "carbon"."""
    hs4 = np.asarray(k) // 100
    out = np.full(hs4.shape, "carbon", dtype=object)
    for grade, ranges in grades.items():
        for lo, hi in ranges:
            out[(hs4 >= lo) & (hs4 <= hi)] = grade
    return out


# ---------------------------------------------------------
# Loading
# ---------------------------------------------------------


def load_scope_flows(input_dir, years, region_type, config):
    """Inter-region, in-scope iso3 x iso3 x HS6 flows from A_3d2 for the given years.

    Returns columns: year, exp_iso3, imp_iso3, exp_reg, imp_reg, k, q (t), v (kUSD),
    category, grade.
    """
    mix_cfg = config["export_mix_index"]
    mappings = config["region_mappings"][region_type]
    exp_col, imp_col = mappings["exp_column"], mappings["imp_column"]
    excluded = excluded_hs6_codes(config)
    cat_map = hs6_category_map(config, mix_cfg["leaf_categories"])

    frames = []
    for year in years:
        for hs in mix_cfg["hs_chapters"]:
            path = Path(input_dir) / A3D2_FILENAME_TEMPLATE.format(hs=hs, year=year)
            if not path.exists():
                print(f"   Missing: HS{hs} Y{year}")
                continue
            df = pd.read_parquet(
                path, columns=["year", "exp_iso3", "imp_iso3", exp_col, imp_col, "k", "q", "v"]
            )
            df = df.rename(columns={exp_col: "exp_reg", imp_col: "imp_reg"})
            df = df[(df["k"] // 10000 == hs) & ~df["k"].isin(excluded)]
            # Rows with a value but no quantity (missing BACI q) are dropped: they carry no
            # unit value. A_3f keeps their value in its v sums, so its v/q runs slightly
            # higher than v_keur/exports_t here (tonnes match A_3f exactly).
            df = df[(df["q"] > 0) & (df["v"] > 0)]
            n_missing = df["exp_reg"].isna().sum() + df["imp_reg"].isna().sum()
            if n_missing:
                raise ValueError(
                    f"{path.name}: {n_missing} rows without a {region_type} region -- the A_3d2 file "
                    f"predates support for this region type; regenerate it before running A_3h."
                )
            df = df[df["exp_reg"] != df["imp_reg"]]
            df["category"] = df["k"].map(cat_map).fillna(f"other_HS{hs}")
            frames.append(df)
    if not frames:
        raise FileNotFoundError(f"No A_3d2 files found in {input_dir} for years {years}")
    flows = pd.concat(frames, ignore_index=True)
    flows["grade"] = grade_of_hs6(flows["k"].to_numpy(), mix_cfg["grades"])
    return flows


# ---------------------------------------------------------
# Shift-share decomposition
# ---------------------------------------------------------


def shift_share(flows, product_col):
    """Per (year, exp_reg): uv_idx, mix_idx and price_idx at the given product level.

    World prices p_k are value/tonnes over all inter-region flows of that year;
    uv_idx = mix_idx * price_idx holds exactly.
    """
    by_k = flows.groupby(["year", product_col], as_index=False)[["q", "v"]].sum()
    by_k["p_k"] = by_k["v"] / by_k["q"]
    world = flows.groupby("year")[["q", "v"]].sum()
    p_w = (world["v"] / world["q"]).rename("p_w")

    ik = flows.groupby(["year", "exp_reg", product_col], as_index=False)[["q", "v"]].sum()
    ik = ik.merge(by_k[["year", product_col, "p_k"]], on=["year", product_col])
    ik["v_at_world"] = ik["q"] * ik["p_k"]
    reg = ik.groupby(["year", "exp_reg"])[["q", "v", "v_at_world"]].sum()
    reg = reg.join(p_w, on="year")
    out = pd.DataFrame(index=reg.index)
    out["uv_idx"] = reg["v"] / reg["q"] / reg["p_w"]
    out["mix_idx"] = reg["v_at_world"] / reg["q"] / reg["p_w"]
    out["price_idx"] = out["uv_idx"] / out["mix_idx"]
    return out


def shift_share_dest(flows, product_col, dest_col="imp_reg"):
    """Per (year, exp_reg): price_idx split into destination mix and price net of destination.

    Adds a destination step between product mix and own pricing (chained, product first):
        dest_idx      = sum_kd s_ikd * p_kd / sum_k s_ik * p_k
                        (own products and markets at world prices *in those markets*, vs
                        own products at world prices overall)
        price_net_idx = uv_i / sum_kd s_ikd * p_kd
                        (own prices vs world prices for the same product in the same market)
    with p_kd the world price of product k into destination d (all inter-region flows of
    that year). Product first keeps mix_idx exactly as in shift_share(), so
    price_idx = dest_idx * price_net_idx and uv_idx = mix_idx * dest_idx * price_net_idx.
    """
    by_k = flows.groupby(["year", product_col], as_index=False)[["q", "v"]].sum()
    by_k["p_k"] = by_k["v"] / by_k["q"]
    by_kd = flows.groupby(["year", product_col, dest_col], as_index=False)[["q", "v"]].sum()
    by_kd["p_kd"] = by_kd["v"] / by_kd["q"]

    ikd = flows.groupby(["year", "exp_reg", product_col, dest_col], as_index=False)[
        ["q", "v"]
    ].sum()
    ikd = ikd.merge(by_k[["year", product_col, "p_k"]], on=["year", product_col])
    ikd = ikd.merge(
        by_kd[["year", product_col, dest_col, "p_kd"]], on=["year", product_col, dest_col]
    )
    ikd["v_at_world"] = ikd["q"] * ikd["p_k"]
    ikd["v_at_world_dest"] = ikd["q"] * ikd["p_kd"]
    reg = ikd.groupby(["year", "exp_reg"])[["v", "v_at_world", "v_at_world_dest"]].sum()
    out = pd.DataFrame(index=reg.index)
    out["dest_idx"] = reg["v_at_world_dest"] / reg["v_at_world"]
    out["price_net_idx"] = reg["v"] / reg["v_at_world_dest"]
    return out


# ---------------------------------------------------------
# Fixed-effects regression
# ---------------------------------------------------------


def weighted_fixed_effects(codes, y, w, max_iter=2000, tol=1e-9):
    """Weighted least squares y = mu + sum_b fe_b[codes_b] + e by alternating projections.

    codes: list of integer arrays (0..n_b-1), one per fixed-effect block. Each pass sets
    every block's effects to the weighted mean residual of its cells given the others;
    this converges to the dummy-variable WLS solution (effects identified up to one
    constant per block, which callers normalise).

    Returns (effects, r2, n_iter, converged) with effects a list of arrays.
    """
    y = np.asarray(y, dtype=float)
    w = np.asarray(w, dtype=float)
    effects = [np.zeros(int(c.max()) + 1) for c in codes]
    wsums = [np.bincount(c, weights=w, minlength=len(e)) for c, e in zip(codes, effects)]
    mu = np.average(y, weights=w)
    resid = y - mu
    converged = False
    n_iter = 0
    for n_iter in range(1, max_iter + 1):
        max_change = 0.0
        for c, e, ws in zip(codes, effects, wsums):
            resid += e[c]
            new = np.bincount(c, weights=w * resid, minlength=len(e)) / np.where(ws > 0, ws, 1.0)
            max_change = max(max_change, float(np.max(np.abs(new - e))))
            e[:] = new
            resid -= e[c]
        if max_change < tol:
            converged = True
            break
    tss = np.sum(w * (y - mu) ** 2)
    r2 = 1.0 - np.sum(w * resid**2) / tss if tss > 0 else np.nan
    return effects, r2, n_iter, converged


def exporter_effects(cells, max_iter, tol):
    """Region exporter effects for one year's cells (columns exp_iso3, imp_iso3, k, exp_reg, q, uv).

    Fits ln uv = mu + g_o + d_k + z_d on cells, aggregates country effects to regions as
    the tonnage-weighted mean of g_o, and normalises so that the tonnage-weighted mean of
    ln(effect) across regions is 0. Returns (Series of effects by region, r2).
    """
    if cells.empty:
        return pd.Series(dtype=float), np.nan
    exp_codes, exp_names = pd.factorize(cells["exp_iso3"])
    k_codes, _ = pd.factorize(cells["k"])
    imp_codes, _ = pd.factorize(cells["imp_iso3"])
    effects, r2, n_iter, converged = weighted_fixed_effects(
        [exp_codes, k_codes, imp_codes],
        np.log(cells["uv"].to_numpy()),
        cells["q"].to_numpy(),
        max_iter=max_iter,
        tol=tol,
    )
    if not converged:
        print(f"   Warning: fixed effects did not converge within {max_iter} iterations")
    country = pd.DataFrame({"exp_iso3": exp_names, "g": effects[0]})
    weights = cells.groupby("exp_iso3").agg(q=("q", "sum"), exp_reg=("exp_reg", "first"))
    country = country.join(weights, on="exp_iso3")
    country["gq"] = country["g"] * country["q"]
    region = country.groupby("exp_reg")[["gq", "q"]].sum()
    region["g"] = region["gq"] / region["q"]
    ln_effect = region["g"] - np.average(region["g"], weights=region["q"])
    return np.exp(ln_effect), r2


# ---------------------------------------------------------
# Main computation
# ---------------------------------------------------------


def compute_export_mix_index(flows, config):
    """Per (year, region) export mix index table from in-scope inter-region flows."""
    mix_cfg = config["export_mix_index"]
    min_q = float(mix_cfg["min_cell_tonnes"])

    totals = flows.groupby(["year", "exp_reg"]).agg(
        exports_t=("q", "sum"), v_kusd=("v", "sum"), n_hs6=("k", "nunique")
    )
    hs6 = shift_share(flows, "k").add_suffix("_hs6")
    cat = shift_share(flows, "category").add_suffix("_cat")
    out = totals.join(hs6[["uv_idx_hs6", "mix_idx_hs6", "price_idx_hs6"]]).join(
        cat[["mix_idx_cat", "price_idx_cat"]]
    )
    out = out.rename(columns={"uv_idx_hs6": "uv_idx"})
    # Destination split of price_idx (added columns; mix_idx/price_idx above are unchanged)
    out = out.join(shift_share_dest(flows, "k").add_suffix("_hs6")).join(
        shift_share_dest(flows, "category").add_suffix("_cat")
    )

    grade_q = flows.pivot_table(
        index=["year", "exp_reg"], columns="grade", values="q", aggfunc="sum", fill_value=0.0
    )
    for grade in ["iron", "carbon", "stainless", "alloy"]:
        col = grade_q[grade] if grade in grade_q.columns else 0.0
        out[f"share_{grade}"] = col / out["exports_t"]

    # Fixed effects per year on exporter-country x importer-country x HS6 cells
    cells = flows.groupby(["year", "exp_iso3", "imp_iso3", "k"], as_index=False).agg(
        q=("q", "sum"), v=("v", "sum"), exp_reg=("exp_reg", "first"), grade=("grade", "first")
    )
    cells = cells[cells["q"] >= min_q]
    cells["uv"] = cells["v"] / cells["q"]
    fe_rows = []
    for year, cy in cells.groupby("year"):
        print(f"   Fixed effects {year}: {len(cy):,} cells")
        fe_all, r2_all = exporter_effects(cy, mix_cfg["fe_max_iter"], mix_cfg["fe_tol"])
        fe_carbon, r2_carbon = exporter_effects(
            cy[cy["grade"] == "carbon"], mix_cfg["fe_max_iter"], mix_cfg["fe_tol"]
        )
        fe = pd.DataFrame({"fe_all": fe_all, "fe_carbon": fe_carbon})
        fe["r2_fe_all"] = r2_all
        fe["r2_fe_carbon"] = r2_carbon
        fe["year"] = year
        fe_rows.append(fe.rename_axis("exp_reg").reset_index())
    if fe_rows:
        out = out.join(pd.concat(fe_rows).set_index(["year", "exp_reg"]))
    else:
        out[["fe_all", "fe_carbon", "r2_fe_all", "r2_fe_carbon"]] = np.nan

    out = out.reset_index().rename(columns={"exp_reg": "region"})
    eur_fallback_rates = config.get("currency_conversion_fallback", {}).get("usd_to_eur") or {}
    out = utils.add_eur_column(
        out, "year", "v_kusd", output_col="v_keur", fallback_rates=eur_fallback_rates
    )
    out["uv_eur_per_t"] = out["v_keur"] * 1000.0 / out["exports_t"]
    out["mix_adj_uv_eur_per_t"] = out["uv_eur_per_t"] / out["mix_idx_hs6"]
    out["mix_dest_adj_uv_eur_per_t"] = out["mix_adj_uv_eur_per_t"] / out["dest_idx_hs6"]
    return out[OUTPUT_COLUMNS].sort_values(["year", "region"]).reset_index(drop=True)


def run_export_mix_index(input_dir, output, output_ext, region_type="REMIND", years=None):
    """Build A_3h for one region type and write it to both model_inputs locations."""
    print(f">>> A_3h: export product-mix index (region type: {region_type})")
    config = utils.get_config()
    if years is None:
        years = range(defs.START_YEAR, defs.END_YEAR + 1)
    flows = load_scope_flows(input_dir, years, region_type, config)
    print(f"   Loaded {len(flows):,} in-scope inter-region HS6 flows")
    result = compute_export_mix_index(flows, config)

    for path in (output, output_ext):
        path = Path(path)
        os.makedirs(path.parent, exist_ok=True)
        result.to_parquet(path, index=False, compression="snappy", engine="pyarrow")
        print(f"   Saved: {path} ({len(result):,} rows)")
    return result
