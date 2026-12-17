# ============================================================================
# A_11d: Steel-iq Supply Curve Selection (best-fit hierarchy + future-year projections)
# ============================================================================
"""Fit the eight candidate functional forms (see A_11_steel_iq_utils_curve_fitting.py) to every Steel-iq
(mode, region) price ladder, select the single best one per the user-specified hierarchy of
preferences (only strictly convex, increasing exp/power fits are eligible), and -- for each of the
`PROJECTION_BASE_MODES` scenarios only -- also stretch each
curve horizontally to REMIND `remind.default` production projections (2030-2050, both region
types) and refit/reselect through the same pipeline.

Flat ladders (every plant at the same price, e.g. a single-plant region) have no strictly convex
fit. They get a synthetic exp curve instead (`fit_source="flat_ladder"`, see
`flat_ladder_params`): its size-free steepness k = b*x_max is the median ln(y(x_max)/y(0)) of the
fitted curves of the same file in FLAT_LADDER_K_SCENARIO's "baseline" year, and its 0 Mt value is
set so the curve's mean price over [0, x_max] equals the ladder's single price. Every other curve
without an eligible fit is dropped (no selected-fit row).

This script reads A_11a's merged Steel-iq CSV directly and applies a zero-anchored methodology
(no WorldSteel/A_4 quantity stretch).

Two outputs per (region_type, route_group):
- `fit_summary`: all 8 candidates x every curve (comparison table, mirrors A_10a's fit_summary
  convention). Intermediate, not a model_inputs deliverable.
- `selected_fit`: one row per curve with `selected_fit_model` and that model's own parameters
  (mirrors A_10a's selected_fit convention). This is the model_inputs deliverable.

A "curve" here is one (scenario, region, year) triple: `year="baseline"` for every scenario's
current-day curve, or `year="2030".."2050"` for the `remind.default[0]`-scenario projected curves
of each `PROJECTION_BASE_MODES` Steel-iq scenario (both region types -- REMIND via
A_5b_REMIND_regional_dri_share_and_steel_demand.parquet, ATLAS via
A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet, joined on region code).

By default the Snakefile passes the A_5d income-capped files (identical schema, config
`steel_iq.projection.apply_income_cap`) instead of A_5b: the three columns mapped in
`route_group_to_a5b_column` (non_dri_steel_demand_mt for `combined`, BF_BOF for `fossil_unabated`,
SCRAP_EAF for `scrap_eaf`) are then REMIND's trajectories with their 5-year CAGRs capped by the
historical GEM capacity-growth bounds of the region's income group (A_5c / A_5d).

The `year="baseline"` curve's quantity axis is rebased so its own max lines up with REMIND's
BASELINE_YEAR (2025) production target for that region -- not left at Steel-iq's raw plant-
capacity scale, which is a different (larger) quantity than REMIND's reported production for
most regions (e.g. ~2.2x for MEA/REF -- real regional over-capacity, not a data error). This
keeps "today" internally consistent with what every other year already means in this pipeline's
own terms; the projected years (2030-2050) are unaffected either way, since their own target
always fixes their curve's endpoint regardless of which denominator was used along the way.

Config `steel_iq.projection.quantity_basis: steel_iq_capacity` replaces those REMIND production
targets with Steel-iq CAPACITY targets (`build_capacity_plan`, extra CLI inputs required):
- baseline: each scenario's own Steel-iq capacity per route, corrected per
  `capacity_basis.baseline_adjustment`: "country_reconciliation" (default) scales every plant row
  (all scenarios, incl. the MIC3 base rows) by its country's A_11e plant factor before the ladders
  are built (`--capacity-reconciliation`); "worldsteel_floor" (old) raises the region total to its
  max WorldSteel (A_4) production over `worldsteel_floor_years` (routes scaled alike); "none";
- combined: baseline total x A_5d non_dri_steel_demand_mt(year) / A_5d(BASELINE_YEAR);
- total (A_11d-only target group, `combined` plants): the combined target x REMIND's raw (A_5b)
  raw_steel_demand_mt / non_dri_steel_demand_mt of that year (>= 1), i.e. the GEM-capped combined
  capacity plus REMIND's DRI production share on top -- for ATLAS single-fossil runs, where fossil
  serves all demand incl. DRI;
- fossil_unabated: previous level x A_5d BF_BOF growth of the period (income-capped), minus the
  EAF capacity switched to scrap in that period (outside the CAGR bound);
- scrap_eaf: desired level = previous x REMIND's raw (A_5b) SCRAP_EAF growth, and with
  `scrap_target: level` at least REMIND's raw SCRAP_EAF level. The increase is taken first from the
  EAFs inside fossil_unabated (uncapped switch), then from new build limited by the GEM EAF/IF
  income-group bound (A_5d capping trace; ATLAS regions use their parent REMIND region); declines
  are limited by the lower bound. Additions may not lift scrap above A_6d available scrap.
The first period applies BASELINE_YEAR->first-projection-year growth to the 2026 Steel-iq capacity.
The plan is written next to fit_summary as A_11d_steel_iq_capacity_plan_<region_type>_<route>.

With `--mic3-deltas` (A_12a's A_12a_mic3_steel_cost_deltas.csv, config.yaml `mic3:`), every MIC3
track becomes one more scenario: the baseline_2026 plant rows plus that track's additive EUR/t shift
for this route group and fit year, added uniformly to every plant whose iso3 lies in the configured
REMIND regions, then refitted with baseline_2026's functional form ("baseline" rebased to the same
BASELINE_YEAR target, projection years stretched to the same A_5b/A_5d targets as baseline_2026).
Where a whole region is shifted (every REMIND region, ATLAS EUR) this is a parallel shift that
keeps the plant order; a region only partly in MIC3 countries (ATLAS NEU via GBR) can re-sort.
Regions without shifted plants are copied from baseline_2026, so each track covers every region.
Flat ladders stay flat under a parallel shift and get the same synthetic exp curve (k from
baseline_2026) as the unshifted scenarios.

`steel_iq.projection.combined_method` picks how the `combined` curves are built:

- "merged_ladder" (default, `--merged-ladder`): the combined plant-ladder fit is run first, then
  every (scenario, region, year) with both a fossil_unabated and a scrap_eaf selected fit is
  replaced by a free refit of the merged plant ladder -- each part's (A_11e-scaled) ladder
  stretched to its own A_11d max, pooled by price (`fit_source="merged_ladder"`). The combined max
  is then fossil + scrap max. Curves with only one route in a region and MIC3 tracks keep the
  plant-ladder fit.
- "plant_ladder": the combined plant ladder fitted with its own quantity target.
- "sum_of_fits" (old `combined_from_parts: true`): see below.

With "sum_of_fits" (`--combined-from-parts`), the `combined` curves are
not fitted from the combined plant ladder: for every (scenario, region, year) the selected
fossil_unabated and scrap_eaf curves are summed horizontally (supply at a price = sum of the parts'
supplies), sampled at N_SUM_POINTS quantities and refitted through the same selection
(`fit_source="horizontal_sum"`; a curve with only one fitted part copies it, "single_part"). The
combined max is then fossil + scrap max (additive quantities). The summed curve itself is NOT convex
where a dearer part only starts supplying (its slope drops there), so a single convex exp/power
refit can still lie above a part, mostly near Mt=0 -- see the [SUM] log line. The combined quantity
target and MIC3 cost shift are unused; MIC3 tracks follow from the parts' tracks.

Column naming for `linear_*`/`exp_*`/`power_*`/`anchor_cost_EUR_p_t` matches
ATLAS-Trade-public/src/supply_curves.py's curve registry field names exactly, so this file is
drop-in-ready whenever the sibling ATLAS-Trade repo is wired up to consume it (not done in this
change -- see the plan this was implemented from). `anchor_cost_EUR_p_t` is the power model's own
fitted "price at Mt=0" (== y0 for power_anchored, a free parameter for power_free, NaN for every
other model) -- not to be confused with `min_cost_eur_per_t`, which is the curve's own observed
cheapest price (y0) and is always populated regardless of which model was selected.

Uses Approach B: loads config.yaml directly in the script, matching A_10a.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from config import paths as P  # noqa: E402
from src.pre_processing.A_11_steel_iq_utils_curve_fitting import (  # noqa: E402
    MODEL_ORDER,
    _prepare_steel_iq_prices,
    fit_all,
    is_valid,
    select_best_fit,
)
from src.pre_processing.A_11e_steel_iq_capacity_reconciliation import (  # noqa: E402
    apply_plant_factors,
    load_plant_factors,
)

# Load config directly (Approach B)
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

STEEL_IQ_CONFIG = CONFIG.get("steel_iq", {})
PROJECTION_CONFIG = STEEL_IQ_CONFIG.get("projection", {})
REMIND_CONFIG = CONFIG.get("remind", {})

PROJECTION_YEARS: list[int] = PROJECTION_CONFIG.get("years", [2030, 2035, 2040, 2045, 2050])
# The "baseline"/today curve is rebased to REMIND's OWN production value at this year (not left
# at Steel-iq's raw plant-capacity scale) -- see process_steel_iq_supply_curve_selection's
# docstring note below for why.
BASELINE_YEAR: int = 2025
PROJECTION_BASE_MODES: list[str] = PROJECTION_CONFIG.get("base_modes", ["baseline_2026"])
ROUTE_GROUP_TO_A5B_COLUMN: dict[str, str] = PROJECTION_CONFIG.get(
    "route_group_to_a5b_column",
    {"combined": "raw_steel_demand_mt", "scrap_eaf": "SCRAP_EAF", "fossil_unabated": "BF_BOF"},
)

# Scenario whose "baseline"-year fitted curves set the steepness k of the flat-ladder curves (one
# k per region_type x route_group file, fixed across scenarios so a price shock doesn't also
# change the synthetic curves' shape).
FLAT_LADDER_K_SCENARIO = "baseline_2026"
FIT_SOURCE_FITTED = "fitted"
FIT_SOURCE_FLAT = "flat_ladder"

REGION_COL = {"ATLAS": "ATLAS_CODE", "REMIND": "remind_region"}
A5B_REGION_COL = {"ATLAS": "atlas_region", "REMIND": "remind_region"}

QUANTITY_BASES = ("remind_production", "steel_iq_capacity")
QUANTITY_BASIS: str = PROJECTION_CONFIG.get("quantity_basis", "remind_production")
if QUANTITY_BASIS not in QUANTITY_BASES:
    raise ValueError(
        f"steel_iq.projection.quantity_basis must be one of {QUANTITY_BASES}, got {QUANTITY_BASIS!r}"
    )
CAPACITY_CONFIG: dict = PROJECTION_CONFIG.get("capacity_basis", {})
BASELINE_ADJUSTMENTS = ("country_reconciliation", "worldsteel_floor", "none")
BASELINE_ADJUSTMENT: str = CAPACITY_CONFIG.get("baseline_adjustment", "worldsteel_floor")
if BASELINE_ADJUSTMENT not in BASELINE_ADJUSTMENTS:
    raise ValueError(
        f"steel_iq.projection.capacity_basis.baseline_adjustment must be one of "
        f"{BASELINE_ADJUSTMENTS}, got {BASELINE_ADJUSTMENT!r}"
    )
# A_11d-only route groups -> the A_11a route group whose plants they reuse (config
# steel_iq.projection.target_groups). They differ from it only in their quantity target.
TARGET_GROUPS: dict[str, str] = dict(PROJECTION_CONFIG.get("target_groups", {}) or {})
# route group -> capacity-plan column holding that curve's max (Mt)
PLAN_COLUMN = {
    "combined": "combined_Mt",
    "fossil_unabated": "fossil_Mt",
    "scrap_eaf": "scrap_Mt",
    "total": "total_Mt",
}

# MIC3 tracks (config.yaml `mic3:`) are additive cost shifts of this Steel-iq scenario's plants.
MIC3_CONFIG = CONFIG.get("mic3", {})
MIC3_BASE_SCENARIO = "baseline_2026"

_SIGMA_MODELS = {"sigma_free", "sigma_anchored"}


def _param_columns(fit_model: str, params: dict) -> dict:
    """Map a fitted model's internal params to the wide, sparse-by-model output columns (named
    to match ATLAS-Trade-public/src/supply_curves.py's registry fields for exp/power/linear)."""
    cols = {
        "linear_intercept_eur_per_t": np.nan,
        "linear_slope_eur_per_t_per_Mt": np.nan,
        "exp_scale": np.nan,
        "exp_rate": np.nan,
        "anchor_cost_EUR_p_t": np.nan,
        "power_a": np.nan,
        "power_exponent_p": np.nan,
    }
    if not params:
        return cols
    if fit_model == "ols_free":
        cols["linear_intercept_eur_per_t"] = params["a"]
        cols["linear_slope_eur_per_t_per_Mt"] = params["b"]
    elif fit_model == "ols_anchored":
        cols["linear_intercept_eur_per_t"] = params["y0"]
        cols["linear_slope_eur_per_t_per_Mt"] = params["b"]
    elif fit_model == "exp_free":
        cols["exp_scale"] = params["a"]
        cols["exp_rate"] = params["b"]
    elif fit_model == "exp_anchored":
        cols["exp_scale"] = params["y0"]
        cols["exp_rate"] = params["b"]
    elif fit_model == "power_free":
        cols["anchor_cost_EUR_p_t"] = params["c"]
        cols["power_a"] = params["a"]
        cols["power_exponent_p"] = params["p"]
    elif fit_model == "power_anchored":
        cols["anchor_cost_EUR_p_t"] = params["y0"]
        cols["power_a"] = params["a"]
        cols["power_exponent_p"] = params["p"]
    return cols


def _sigma_columns(fit_model: str, params: dict) -> dict:
    """Comparison-only sigma params, for the fit_summary table only (sigma is never selected)."""
    cols = {
        "sigma_lower": np.nan,
        "sigma_delta": np.nan,
        "sigma_midpoint_Mt": np.nan,
        "sigma_steepness": np.nan,
        "sigma_anchored_delta_EUR_p_t": np.nan,
        "sigma_anchored_steepness": np.nan,
        "sigma_anchored_midpoint_Mt": np.nan,
    }
    if not params or fit_model not in _SIGMA_MODELS:
        return cols
    if fit_model == "sigma_free":
        cols["sigma_lower"] = params["L"]
        cols["sigma_delta"] = params["D"]
        cols["sigma_steepness"] = params["k"]
        cols["sigma_midpoint_Mt"] = params["m"]
    else:
        cols["sigma_anchored_delta_EUR_p_t"] = params["D"]
        cols["sigma_anchored_steepness"] = params["k"]
        cols["sigma_anchored_midpoint_Mt"] = params["m"]
    return cols


def _fit_and_select(
    x: np.ndarray,
    y: np.ndarray,
    region_type: str,
    region: str,
    region_col: str,
    route_group: str,
    scenario: str,
    year_str: str,
    force_model: str | None = None,
) -> tuple[list[dict], dict | None]:
    """Fit all 8 candidates and select the best one for a single (scenario, region, year) curve.
    `force_model` keeps that functional form instead (when it fitted and passes its validity
    condition), recorded in the selection trace together with the free choice.
    Returns (fit_summary_rows [8], selected_fit_row [1]). With no strictly convex, increasing
    candidate, a flat ladder returns a placeholder row (fit_source="flat_ladder",
    selected_fit_model=None) that fill_flat_ladder_rows() completes once k is known; any other
    ladder returns None (dropped)."""
    fits = fit_all(x, y)
    y0 = float(y[0])
    x_max = float(np.max(x))
    best_model, trace = select_best_fit(fits, y0=y0, x_max=x_max)
    if force_model is not None and force_model != best_model:
        forced = fits[force_model]
        if np.isfinite(forced.get("r_squared", np.nan)) and is_valid(
            force_model, forced.get("params", {}), y0, x_max
        ):
            trace = [(force_model, f"forced (free choice: {best_model})")] + trace
            best_model = force_model
        else:
            print(
                f"[WARN] {scenario} {region} {year_str}: cannot keep {force_model} (no valid fit), using {best_model}"
            )

    common = {
        "region_mapping": region_type,
        region_col: str(region),
        "route_group": route_group,
        "scenario": scenario,
        "year": year_str,
    }
    descriptive = {
        "n_price_points": int(len(x)),
        "min_supply_Mt": float(np.min(x)),
        "max_supply_Mt": float(np.max(x)),
        "min_cost_eur_per_t": float(np.min(y)),
        "max_cost_eur_per_t": float(np.max(y)),
    }

    fit_rows = []
    for name in MODEL_ORDER:
        res = fits[name]
        r2 = res.get("r_squared", np.nan)
        rmse = res.get("rmse", np.nan)
        params = res.get("params", {})
        fit_rows.append(
            {
                **common,
                "fit_model": name,
                "r_squared": float(r2) if np.isfinite(r2) else None,
                "rmse": float(rmse) if np.isfinite(rmse) else None,
                **descriptive,
                **_param_columns(name, params),
                **_sigma_columns(name, params),
            }
        )

    trace_str = "; ".join(f"{m}:{status}" for m, status in trace)
    if best_model is None:
        if is_flat_ladder(descriptive["min_cost_eur_per_t"], descriptive["max_cost_eur_per_t"]):
            return fit_rows, {
                **common,
                "selected_fit_model": None,
                "r_squared": np.nan,
                "rmse": np.nan,
                **descriptive,
                **_param_columns("", {}),
                "selection_trace": trace_str,
                "fit_source": FIT_SOURCE_FLAT,
            }
        print(
            f"[DROP] {region_type} {region} {route_group} ({scenario}, {year_str}): no strictly "
            f"convex, increasing fit (price range {descriptive['min_cost_eur_per_t']:.1f}-"
            f"{descriptive['max_cost_eur_per_t']:.1f} EUR/t) -- no selected fit written"
        )
        return fit_rows, None

    sel_res = fits[best_model]
    selected_row = {
        **common,
        "selected_fit_model": best_model,
        "r_squared": float(sel_res["r_squared"]),
        "rmse": float(sel_res["rmse"]),
        **descriptive,
        **_param_columns(best_model, sel_res.get("params", {})),
        "selection_trace": trace_str,
        "fit_source": FIT_SOURCE_FITTED,
    }
    return fit_rows, selected_row


def is_flat_ladder(min_cost: float, max_cost: float) -> bool:
    """Every plant of the ladder at the same price (up to float noise)."""
    return max_cost - min_cost <= 1e-9 * max(abs(min_cost), 1.0)


def _log_price_rise(row: pd.Series) -> float:
    """ln(y(x_max) / y(0)) of a selected exp/power fit row: its size-free steepness."""
    x_max = row["max_supply_Mt"]
    if str(row["selected_fit_model"]).startswith("exp"):
        return float(row["exp_rate"] * x_max)
    c = row["anchor_cost_EUR_p_t"]
    return float(np.log((c + row["power_a"] * x_max ** row["power_exponent_p"]) / c))


def flat_ladder_rate(selected: pd.DataFrame) -> float:
    """k for this file's flat-ladder curves: median ln(y(x_max)/y(0)) over the fitted curves of
    FLAT_LADDER_K_SCENARIO's "baseline" year."""
    ref = selected[
        selected["fit_source"].isin([FIT_SOURCE_FITTED, FIT_SOURCE_SUM, FIT_SOURCE_MERGED])
        & (selected["scenario"] == FLAT_LADDER_K_SCENARIO)
        & (selected["year"] == "baseline")
    ]
    if ref.empty:
        raise ValueError(
            f"No fitted {FLAT_LADDER_K_SCENARIO} baseline curves to derive the flat-ladder rate from."
        )
    return float(np.median([_log_price_rise(r) for _, r in ref.iterrows()]))


def flat_ladder_params(price: float, x_max: float, k: float) -> dict:
    """exp_anchored params y = y0*exp(b*x) with b = k/x_max, and y0 chosen so the curve's mean
    over [0, x_max] equals the ladder's single price: y0*(e^k - 1)/k = price."""
    return {"y0": price * k / np.expm1(k), "b": k / x_max}


def fill_flat_ladder_rows(selected: pd.DataFrame) -> pd.DataFrame:
    """Complete the flat-ladder placeholder rows with their synthetic exp curve (in place of a
    fitted model; r_squared/rmse stay NaN since nothing was fitted)."""
    flat = selected["fit_source"] == FIT_SOURCE_FLAT
    if not flat.any():
        return selected
    k = flat_ladder_rate(selected)
    selected = selected.copy()
    for idx in selected.index[flat]:
        row = selected.loc[idx]
        params = flat_ladder_params(row["min_cost_eur_per_t"], row["max_supply_Mt"], k)
        for col, val in _param_columns("exp_anchored", params).items():
            selected.at[idx, col] = val
        selected.at[idx, "selected_fit_model"] = "exp_anchored"
        selected.at[idx, "selection_trace"] = (
            f"{row['selection_trace']}; flat_ladder: synthetic exp, k={k:.4f} (median of the "
            f"{FLAT_LADDER_K_SCENARIO} fitted curves), mean price over [0, x_max] = ladder price"
        )
    print(f"[FLAT] {int(flat.sum())} flat-ladder curves given a synthetic exp curve, k={k:.4f}")
    return selected


# --- combined = horizontal sum of the fitted fossil_unabated + scrap_eaf curves -----------------
FIT_SOURCE_SUM = "horizontal_sum"
FIT_SOURCE_SINGLE_PART = "single_part"
COMBINED_PARTS = ("fossil_unabated", "scrap_eaf")
# quantity points sampled on the summed curve for the refit (incl. Mt=0)
N_SUM_POINTS = 51
# price grid used to invert the summed supply Q(P) = sum of the parts' Q_i(P)
N_SUM_PRICE_GRID = 4001
# tolerance (EUR/t) above which a combined curve above one of its parts is reported
SUM_CHECK_TOL_EUR = 1.0


def curve_cost(row: pd.Series | dict, x: np.ndarray | float) -> np.ndarray:
    """Cost (EUR/t) of a selected exp/power fit row at supply x (Mt)."""
    x = np.asarray(x, dtype=float)
    model = str(row["selected_fit_model"])
    if model.startswith("power"):
        return row["anchor_cost_EUR_p_t"] + row["power_a"] * np.power(
            np.maximum(x, 0.0), row["power_exponent_p"]
        )
    if model.startswith("exp"):
        return row["exp_scale"] * np.exp(row["exp_rate"] * x)
    raise ValueError(f"curve_cost: unsupported fit model {model!r}")


def curve_supply(row: pd.Series | dict, price: np.ndarray) -> np.ndarray:
    """Inverse of curve_cost: supply (Mt) at `price`, clipped to [0, max_supply_Mt]."""
    price = np.asarray(price, dtype=float)
    model = str(row["selected_fit_model"])
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        if model.startswith("power"):
            rise = np.maximum(price - row["anchor_cost_EUR_p_t"], 0.0)
            x = np.power(rise / row["power_a"], 1.0 / row["power_exponent_p"])
        elif model.startswith("exp"):
            x = np.log(np.maximum(price / row["exp_scale"], 1.0)) / row["exp_rate"]
        else:
            raise ValueError(f"curve_supply: unsupported fit model {model!r}")
    return np.clip(np.nan_to_num(x, nan=0.0, posinf=np.inf), 0.0, float(row["max_supply_Mt"]))


def horizontal_sum_points(parts: list[pd.Series]) -> tuple[np.ndarray, np.ndarray]:
    """(x, y) points on the horizontal sum of the parts' fitted curves: at every price the summed
    supply is the sum of the parts' supplies. Sampled at N_SUM_POINTS quantities evenly spaced on
    [0, sum of the parts' max_supply_Mt]; y[0] is the cheapest part's Mt=0 price. The parts are
    convex and increasing, so this sum is convex and increasing as well (a price gap between one
    part's top and the other's start shows up as a vertical step)."""
    p_lo = min(float(curve_cost(r, 0.0)) for r in parts)
    p_hi = max(float(curve_cost(r, r["max_supply_Mt"])) for r in parts)
    prices = np.linspace(p_lo, p_hi, N_SUM_PRICE_GRID)
    q = np.maximum.accumulate(sum(curve_supply(r, prices) for r in parts))
    q[-1] = sum(float(r["max_supply_Mt"]) for r in parts)
    x = np.linspace(0.0, q[-1], N_SUM_POINTS)
    y = np.interp(x, q, prices)
    return x, y


def combined_excess_over_parts(
    combined: pd.Series | dict, parts: list[pd.Series], n: int = 400
) -> float:
    """Largest amount (EUR/t) by which the combined curve lies above any part at the same supply,
    over each part's own range. <= 0 for a consistent combined curve (the combined supply at any
    price is at least each part's)."""
    x = np.linspace(0.0, float(combined["max_supply_Mt"]), n)
    c = curve_cost(combined, x)
    excess = -np.inf
    for r in parts:
        inside = x <= float(r["max_supply_Mt"])
        if inside.any():
            excess = max(excess, float(np.max(c[inside] - curve_cost(r, x[inside]))))
    return excess


def derive_combined_from_parts(
    part_paths: dict[str, Path], region_type: str, region_col: str
) -> tuple[list[dict], list[dict]]:
    """Combined curves from the selected fossil_unabated and scrap_eaf fits (instead of fitting
    the combined plant ladder with its own quantity target): for every (scenario, region, year)
    the two fitted curves are summed horizontally and the result refitted/reselected through
    _fit_and_select. MIC3 tracks keep MIC3_BASE_SCENARIO's (derived) functional form when
    mic3.keep_base_fit_model is set. A curve with only one part fitted is copied from that part.
    Returns (fit_summary_rows, selected_rows); the latter still go through fill_flat_ladder_rows."""
    parts = {}
    for group in COMBINED_PARTS:
        df = pd.read_parquet(part_paths[group])
        if region_col not in df.columns:
            raise KeyError(f"{part_paths[group]}: region column {region_col!r} missing")
        df = df[df["selected_fit_model"].notna()]
        parts[group] = {
            (str(r["scenario"]), str(r[region_col]), str(r["year"])): r for _, r in df.iterrows()
        }
    keys = sorted(set().union(*(p.keys() for p in parts.values())))

    keep_base_model = bool(MIC3_CONFIG.get("keep_base_fit_model", True))
    mic3_tracks = (
        set(MIC3_CONFIG.get("tracks", {}) or {}) if MIC3_CONFIG.get("enabled", False) else set()
    )
    # MIC3_BASE_SCENARIO first, so its derived form is known when its MIC3 tracks are refitted
    keys.sort(key=lambda k: (k[0] in mic3_tracks, k))

    fit_rows: list[dict] = []
    selected_rows: list[dict] = []
    base_model: dict[tuple[str, str], str] = {}
    n_single = 0
    excess_report = []
    for scenario, region, year in keys:
        present = [
            parts[g][(scenario, region, year)]
            for g in COMBINED_PARTS
            if (scenario, region, year) in parts[g]
        ]
        if len(present) == 1:
            src = present[0]
            row = src.to_dict()
            row["route_group"] = "combined"
            row["selection_trace"] = (
                f"{src['selection_trace']}; combined = {src['route_group']} only (other part not fitted)"
            )
            row["fit_source"] = FIT_SOURCE_SINGLE_PART
            selected_rows.append(row)
            n_single += 1
            print(
                f"[SUM] {region_type} {region} ({scenario}, {year}): "
                f"only {src['route_group']} fitted -- combined copies it"
            )
            continue

        x, y = horizontal_sum_points(present)
        force = (
            base_model.get((region, year))
            if (scenario in mic3_tracks and keep_base_model)
            else None
        )
        fits, selected = _fit_and_select(
            x, y, region_type, region, region_col, "combined", scenario, year, force
        )
        fit_rows.extend(fits)
        if selected is None:
            continue
        selected["selection_trace"] = (
            f"{selected['selection_trace']}; horizontal sum of fitted fossil_unabated + scrap_eaf "
            f"({N_SUM_POINTS} points)"
        )
        if selected["fit_source"] == FIT_SOURCE_FITTED:
            selected["fit_source"] = FIT_SOURCE_SUM
            excess = combined_excess_over_parts(selected, present)
            excess_report.append((excess, scenario, region, year))
        if scenario == MIC3_BASE_SCENARIO and selected["selected_fit_model"] is not None:
            base_model[(region, year)] = selected["selected_fit_model"]
        selected_rows.append(selected)

    if excess_report:
        ex = np.array([e[0] for e in excess_report])
        worst = max(excess_report)
        print(
            f"[SUM] {region_type} combined: {len(excess_report)} curves refitted to the horizontal sum "
            f"of their parts ({n_single} single-part copies). Combined above a part by > "
            f"{SUM_CHECK_TOL_EUR} EUR/t: {int((ex > SUM_CHECK_TOL_EUR).sum())} curves, median excess "
            f"{np.median(ex):.2f}, worst {worst[0]:.1f} EUR/t ({worst[2]} {worst[1]} {worst[3]})"
        )
    return fit_rows, selected_rows


# --- combined = refit of the merged fossil_unabated + scrap_eaf plant ladders --------------------
FIT_SOURCE_MERGED = "merged_ladder"


def merged_ladder_points(
    ladders: list[pd.DataFrame], targets: list[float]
) -> tuple[np.ndarray, np.ndarray]:
    """(x, y) of the merged plant ladder: each part's ladder (sorted by price, cumulative supply
    `steel_iq_cumulative_supply_Mt`) is stretched to its own target max (its selected fit's
    max_supply_Mt for that scenario/region/year), the plant steps of both parts are pooled by
    price, and the cumulative supply is taken over the pooled steps. x starts at 0 with the
    cheapest price."""
    steps = []
    for lad, target in zip(ladders, targets):
        x = lad["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)
        steps.append(
            pd.DataFrame(
                {
                    "p": lad["total_cost_eur_per_t"].to_numpy(dtype=float),
                    "w": np.diff(x, prepend=0.0) * (float(target) / float(x.max())),
                }
            )
        )
    s = pd.concat(steps).groupby("p", as_index=False)["w"].sum().sort_values("p")
    s = s[s["w"] > 0]
    x = np.concatenate([[0.0], s["w"].cumsum().to_numpy()])
    y = np.concatenate([[s["p"].iloc[0]], s["p"].to_numpy()])
    return x, y


def apply_merged_ladder_combined(
    fit_summary_rows: list[dict],
    selected_rows: list[dict],
    part_fits: dict[str, Path],
    part_csvs: dict[str, Path],
    plant_factors: pd.DataFrame | None,
    region_type: str,
    region_col: str,
) -> tuple[list[dict], list[dict]]:
    """combined_method merged_ladder: replace every combined curve whose (scenario, region, year)
    has both a fossil_unabated and a scrap_eaf selected fit and both part plant ladders by a free
    refit (_fit_and_select) of the merged ladder (merged_ladder_points). The part ladders get the
    same A_11e plant factors as the combined ladder. Curves without both parts (e.g. a region
    with one route only, or MIC3 tracks, which have no plant ladder of their own) keep the
    combined plant-ladder fit."""
    parts = {}
    for group in COMBINED_PARTS:
        df = pd.read_parquet(part_fits[group])
        df = df[df["selected_fit_model"].notna()]
        parts[group] = {
            (str(r["scenario"]), str(r[region_col]), str(r["year"])): r for _, r in df.iterrows()
        }
    ladders = {}
    for group in COMBINED_PARTS:
        raw = pd.read_csv(part_csvs[group])
        if plant_factors is not None:
            raw = apply_plant_factors(raw, plant_factors, region_col)
        lad = _prepare_steel_iq_prices(raw, region_col)
        lad[region_col] = lad[region_col].astype(str)
        ladders[group] = {
            (str(mode), region): d.sort_values(
                ["total_cost_eur_per_t", "steel_iq_cumulative_supply_Mt"]
            )
            for (mode, region), d in lad.groupby(["mode", region_col])
        }

    new_selected: list[dict] = []
    replaced: dict[tuple[str, str, str], list[dict]] = {}
    kept: list[tuple[str, str, str]] = []
    excess = []
    for row in selected_rows:
        key = (str(row["scenario"]), str(row[region_col]), str(row["year"]))
        mode = f"steel-iq_{key[0]}"
        have = all(key in parts[g] and (mode, key[1]) in ladders[g] for g in COMBINED_PARTS)
        if not have:
            kept.append(key)
            new_selected.append(row)
            continue
        part_rows = [parts[g][key] for g in COMBINED_PARTS]
        x, y = merged_ladder_points(
            [ladders[g][(mode, key[1])] for g in COMBINED_PARTS],
            [float(r["max_supply_Mt"]) for r in part_rows],
        )
        fits, selected = _fit_and_select(
            x, y, region_type, key[1], region_col, "combined", key[0], key[2]
        )
        if selected is None or selected["fit_source"] != FIT_SOURCE_FITTED:
            kept.append(key)
            new_selected.append(row)
            continue
        selected["selection_trace"] = (
            f"{selected['selection_trace']}; merged ladder: fossil_unabated + scrap_eaf plants, "
            f"each stretched to its own A_11d max, refit (free selection)"
        )
        selected["fit_source"] = FIT_SOURCE_MERGED
        excess.append(combined_excess_over_parts(selected, part_rows))
        replaced[key] = fits
        new_selected.append(selected)

    new_fit_rows = [
        r
        for r in fit_summary_rows
        if (str(r["scenario"]), str(r[region_col]), str(r["year"])) not in replaced
    ]
    for fits in replaced.values():
        new_fit_rows.extend(fits)

    kept_regions = sorted({k[1] for k in kept if not k[0].startswith("mic3")})
    msg = (
        f"[MERGED] {region_type} combined: {len(replaced)} curves refitted to the merged "
        f"fossil_unabated + scrap_eaf ladder, {len(kept)} kept from the combined plant ladder"
    )
    if kept_regions:
        msg += f" (non-MIC3 regions kept: {kept_regions})"
    print(msg)
    if excess:
        e = np.array(excess)
        print(
            f"[MERGED] combined above a part by > {SUM_CHECK_TOL_EUR} EUR/t: "
            f"{int((e > SUM_CHECK_TOL_EUR).sum())} curves, median {np.median(e):.2f}, "
            f"worst {e.max():.1f} EUR/t"
        )
    return new_fit_rows, new_selected


def _load_a5b_lookup(
    a5b_path: Path, region_type: str, route_group: str, scenario_name: str
) -> pd.Series:
    """(region, year) -> A_5b production target (Mt) for this route_group's mapped column,
    filtered to the configured REMIND default scenario. Includes BASELINE_YEAR alongside
    PROJECTION_YEARS so the "baseline" curve can be rebased to REMIND's own today-value too."""
    df = pd.read_parquet(a5b_path)
    region_col = A5B_REGION_COL[region_type]
    value_col = ROUTE_GROUP_TO_A5B_COLUMN[route_group]
    years = [*PROJECTION_YEARS, BASELINE_YEAR]
    df = df[(df["scenario"] == scenario_name) & (df["Year"].isin(years))]
    return df.set_index([region_col, "Year"])[value_col]


def _a5b_target_value(lookup: pd.Series, region: str, year: int) -> float | None:
    try:
        value = float(lookup.loc[(region, year)])
    except KeyError:
        return None
    if not np.isfinite(value) or value <= 0:
        return None
    return value


class QuantityTargets:
    """Curve max (Mt) per (Steel-iq scenario, region, year); year BASELINE_YEAR = the "baseline"
    curve. remind_production: A_5b/A_5d production of the route group (scenario-independent);
    steel_iq_capacity: the capacity plan of build_capacity_plan (per Steel-iq scenario)."""

    def __init__(
        self, a5b_lookup: pd.Series | None = None, plan: pd.Series | None = None, label: str = ""
    ):
        self.a5b_lookup = a5b_lookup
        self.plan = plan
        self.label = label

    def get(self, scenario: str, region: str, year: int) -> float | None:
        if self.plan is None:
            return _a5b_target_value(self.a5b_lookup, region, year)
        try:
            value = float(self.plan.loc[(scenario, region, year)])
        except KeyError:
            return None
        return value if np.isfinite(value) and value > 0 else None


def _rebase_baseline_x(
    x: np.ndarray,
    targets: QuantityTargets,
    target_scenario: str,
    region_type: str,
    region: str,
    route_group: str,
    label: str,
) -> np.ndarray:
    """Scale the "baseline" ladder so its max equals the BASELINE_YEAR target (left at Steel-iq's
    raw capacity scale, with a [WARN], when there is no usable target)."""
    target = targets.get(target_scenario, region, BASELINE_YEAR)
    if target is None:
        print(
            f"[WARN] {region_type} {region} {route_group} ({label}): no usable {targets.label} "
            f"value at {BASELINE_YEAR} -- baseline curve left at Steel-iq's raw capacity scale."
        )
        return x
    return x * (target / float(np.max(x)))


def _fit_projected_year(
    x: np.ndarray,
    y: np.ndarray,
    x_max_base: float,
    targets: QuantityTargets,
    target_scenario: str,
    year: int,
    region_type: str,
    region: str,
    region_col: str,
    route_group: str,
    scenario: str,
    force_model: str | None = None,
) -> tuple[list[dict], dict] | None:
    """Stretch one ladder horizontally to the target of `year` (factor target / x_max_base) and
    fit/select it. None (with a [SKIP] message) when there is no usable target for this
    region/year."""
    target = targets.get(target_scenario, region, year)
    if target is None:
        print(
            f"[SKIP] projected_{year} {region_type} {region} {route_group} "
            f"({scenario}): no usable {targets.label} value (missing, zero, or non-finite)"
        )
        return None
    g = target / x_max_base
    return _fit_and_select(
        x * g, y, region_type, region, region_col, route_group, scenario, str(year), force_model
    )


def _series_lookup(path: Path, region_col: str, scenario_name: str, column: str) -> pd.Series:
    """(region, Year) -> `column` of an A_5b/A_5d file for the REMIND default scenario."""
    df = pd.read_parquet(path)
    df = df[df["scenario"] == scenario_name]
    return df.set_index([region_col, "Year"])[column]


def _value(lookup: pd.Series, region: str, year: int) -> float:
    try:
        value = float(lookup.loc[(region, year)])
    except KeyError:
        return np.nan
    return value


def _period_factor(lookup: pd.Series, region: str, y0: int, y1: int) -> float:
    """lookup(y1) / lookup(y0); NaN when the start level is missing or not positive."""
    v0, v1 = _value(lookup, region, y0), _value(lookup, region, y1)
    if not (np.isfinite(v0) and np.isfinite(v1)) or v0 <= 0:
        return np.nan
    return v1 / v0


def _atlas_parent_regions(capacity_rows: pd.DataFrame, region_col: str) -> dict[str, str]:
    """ATLAS region -> REMIND (H12) region holding most of its Steel-iq capacity (via plant iso3)."""
    region_map = pd.read_csv(P.REGION_MAP_RAW, usecols=["iso3", "RegionCode"])
    rows = capacity_rows.assign(
        remind=capacity_rows["iso3"].map(dict(zip(region_map["iso3"], region_map["RegionCode"])))
    )
    missing = rows.loc[rows["remind"].isna(), "iso3"].unique()
    if len(missing):
        print(
            f"[WARN] no REMIND region for iso3 {sorted(map(str, missing))} (ignored for the parent-region map)"
        )
    share = rows.dropna(subset=["remind"]).groupby([region_col, "remind"])["capacity_kt_y"].sum()
    parents = share.groupby(level=0).idxmax().map(lambda t: t[1]).to_dict()
    print(f"[CAPACITY] ATLAS -> parent REMIND region for the scrap growth bounds: {parents}")
    return {str(k): v for k, v in parents.items()}


def build_capacity_plan(
    capacity_rows: pd.DataFrame,
    region_type: str,
    a5d_path: Path,
    a5b_raw_path: Path,
    trace_path: Path,
    available_scrap_path: Path,
    worldsteel_path: Path | None,
    scenario_name: str,
) -> pd.DataFrame:
    """Capacity-based curve maxima (Mt) per (scenario, region, year) for all three route groups,
    from A_11a's `combined` CSV (`capacity_rows`, both routes + technology). See the module
    docstring for the rules; one row per scenario/region/year, year BASELINE_YEAR = baseline."""
    region_col = REGION_COL[region_type]
    a5b_region_col = A5B_REGION_COL[region_type]
    rows = capacity_rows.copy()
    rows["capacity_kt_y"] = pd.to_numeric(rows["capacity_kt_y"], errors="coerce")
    rows = rows.dropna(subset=["mode", region_col, "capacity_kt_y"])
    rows[region_col] = rows[region_col].astype(str)
    is_scrap = rows["route"] == "scrap_eaf"
    is_fossil_eaf = (rows["route"] == "fossil_unabated") & (rows["technology"] == "EAF")
    switch = bool(CAPACITY_CONFIG.get("switch_fossil_eaf", True))
    level_target = CAPACITY_CONFIG.get("scrap_target", "level") == "level"
    cap_additions = bool(CAPACITY_CONFIG.get("scrap_cap_on_additions", True))

    cap = (
        rows.assign(
            scrap=np.where(is_scrap, rows["capacity_kt_y"], 0.0),
            pool=np.where(is_fossil_eaf, rows["capacity_kt_y"], 0.0),
            fossil=np.where(rows["route"] == "fossil_unabated", rows["capacity_kt_y"], 0.0),
        )
        .groupby(["mode", region_col])[["scrap", "pool", "fossil"]]
        .sum()
        / 1000.0
    )

    # WorldSteel floor on the region total (all routes scaled by the same factor); baseline
    # adjustment "worldsteel_floor" only -- "country_reconciliation" has already scaled the plants.
    floor: dict = {}
    if BASELINE_ADJUSTMENT == "worldsteel_floor":
        ws = pd.read_parquet(worldsteel_path)
        ws = ws[
            (ws["category"] == CAPACITY_CONFIG.get("worldsteel_category", "P01_crude"))
            & ws["Year"].isin(CAPACITY_CONFIG.get("worldsteel_floor_years", [2022, 2023, 2024]))
        ]
        floor = (ws.groupby("region")["quantity"].max() / 1000.0).to_dict()
    reconciled = BASELINE_ADJUSTMENT == "country_reconciliation"

    a5d_nondri = _series_lookup(a5d_path, a5b_region_col, scenario_name, "non_dri_steel_demand_mt")
    # total = combined x REMIND's raw total / non-DRI production of the same year, i.e. the
    # (GEM-capped) combined target plus REMIND's DRI share on top; never below combined.
    raw_total = _series_lookup(a5b_raw_path, a5b_region_col, scenario_name, "raw_steel_demand_mt")
    raw_nondri = _series_lookup(
        a5b_raw_path, a5b_region_col, scenario_name, "non_dri_steel_demand_mt"
    )

    def dri_uplift(region: str, year: int) -> float:
        """raw total / raw non-DRI production (>= 1); 1 where REMIND has no usable values."""
        t, n = _value(raw_total, region, year), _value(raw_nondri, region, year)
        if not (np.isfinite(t) and np.isfinite(n)) or n <= 0:
            return 1.0
        return max(t / n, 1.0)

    a5d_bfbof = _series_lookup(a5d_path, a5b_region_col, scenario_name, "BF_BOF")
    raw_scrap = _series_lookup(a5b_raw_path, a5b_region_col, scenario_name, "SCRAP_EAF")
    trace = pd.read_parquet(trace_path)
    trace = trace[(trace["scenario"] == scenario_name) & (trace["series"] == "SCRAP_EAF")]
    bounds = trace.set_index(["remind_region", "period_start_year"])[["cap_min", "cap_max"]]
    avail = pd.read_parquet(available_scrap_path).set_index(["region", "Time"])["value_mt"]
    parent = _atlas_parent_regions(rows, region_col) if region_type == "ATLAS" else None

    years = [BASELINE_YEAR, *PROJECTION_YEARS]
    out = []
    for (mode, region), c in cap.iterrows():
        scenario = str(mode).replace("steel-iq_", "", 1)
        scrap, pool, fossil = float(c["scrap"]), float(c["pool"]), float(c["fossil"])
        total = scrap + fossil
        ws_floor = floor.get(region, np.nan)
        floored = bool(np.isfinite(ws_floor) and total > 0 and ws_floor > total)
        if floored:
            f = ws_floor / total
            print(
                f"[FLOOR] {region_type} {region} ({scenario}): Steel-iq capacity {total:.2f} Mt "
                f"< WorldSteel max production {ws_floor:.2f} Mt -- all routes scaled x{f:.3f}"
            )
            scrap, pool, fossil, total = scrap * f, pool * f, fossil * f, ws_floor
        if not switch or scrap <= 0:
            pool = 0.0  # no switch (or no scrap ladder to stretch the switched capacity onto)
        out.append(
            dict(
                scenario=scenario,
                region=region,
                year=BASELINE_YEAR,
                combined_Mt=total,
                total_Mt=total * dri_uplift(region, BASELINE_YEAR),
                fossil_Mt=fossil,
                scrap_Mt=scrap,
                pool_Mt=pool,
                switched_Mt=0.0,
                new_scrap_build_Mt=0.0,
                available_scrap_Mt=_value(avail, region, BASELINE_YEAR),
                worldsteel_floor_applied=floored,
            )
        )
        if scenario not in PROJECTION_BASE_MODES:
            continue

        bound_region = parent.get(region) if parent is not None else region
        for y0, y1 in zip(years[:-1], years[1:]):
            n = y1 - y0
            # combined: own income-capped series (ratio to the BASELINE_YEAR anchor)
            g_comb = _period_factor(a5d_nondri, region, BASELINE_YEAR, y1)
            combined_y1 = total * g_comb if np.isfinite(g_comb) else np.nan
            # total: combined plus REMIND's DRI production share of that year
            total_y1 = combined_y1 * dri_uplift(region, y1)

            # scrap: REMIND raw growth (+ level catch-up), pool first, then GEM-bounded build
            g_raw = _period_factor(raw_scrap, region, y0, y1)
            desired = scrap * g_raw if np.isfinite(g_raw) else scrap
            if level_target and np.isfinite(_value(raw_scrap, region, y1)):
                desired = max(desired, _value(raw_scrap, region, y1))
            try:
                cap_min, cap_max = bounds.loc[(bound_region, y0)]
            except KeyError:
                cap_min, cap_max = np.nan, np.nan
                print(
                    f"[WARN] {region_type} {region}: no SCRAP_EAF bounds for {bound_region} {y0} "
                    f"in the A_5d trace -- scrap growth/decline left unbounded this period"
                )
            avail_y1 = _value(avail, region, y1)
            switched = build = 0.0
            if desired > scrap:
                need = desired - scrap
                switched = min(need, pool)
                build = need - switched
                if np.isfinite(cap_max):
                    build = min(build, max(scrap * ((1 + cap_max) ** n - 1), 0.0))
                if cap_additions and np.isfinite(avail_y1):
                    room = max(avail_y1 - scrap, 0.0)
                    switched = min(switched, room)
                    build = min(build, room - switched)
                scrap_y1 = scrap + switched + build
            else:
                floor_factor = (1 + cap_min) ** n if np.isfinite(cap_min) else 0.0
                scrap_y1 = scrap * max(desired / scrap, floor_factor) if scrap > 0 else 0.0

            # fossil: income-capped BF_BOF growth, minus the switched EAFs (outside the bound)
            g_fos = _period_factor(a5d_bfbof, region, y0, y1)
            if not np.isfinite(g_fos):
                print(
                    f"[WARN] {region_type} {region} {y0}->{y1}: no usable A_5d BF_BOF growth -- fossil level kept"
                )
                g_fos = 1.0
            fossil = max(fossil * g_fos - switched, 0.0)
            pool = min(max(pool - switched, 0.0), fossil)
            scrap = scrap_y1
            out.append(
                dict(
                    scenario=scenario,
                    region=region,
                    year=y1,
                    combined_Mt=combined_y1,
                    total_Mt=total_y1,
                    fossil_Mt=fossil,
                    scrap_Mt=scrap,
                    pool_Mt=pool,
                    switched_Mt=switched,
                    new_scrap_build_Mt=build,
                    available_scrap_Mt=avail_y1,
                    worldsteel_floor_applied=floored,
                )
            )

    plan = pd.DataFrame(out)
    plan["region_type"] = region_type
    plan["capacity_reconciled"] = reconciled
    base = plan[
        (plan["scenario"] == FLAT_LADDER_K_SCENARIO)
        & (plan["year"].isin([BASELINE_YEAR, PROJECTION_YEARS[-1]]))
    ]
    if not base.empty:
        print(
            f"[CAPACITY] {region_type} {FLAT_LADDER_K_SCENARIO} totals (Mt):\n"
            + base.groupby("year")[["combined_Mt", "fossil_Mt", "scrap_Mt", "pool_Mt"]]
            .sum()
            .round(1)
            .to_string()
        )
    return plan


def apply_mic3_shift(
    rows: pd.DataFrame, deltas: pd.DataFrame, iso3_to_region: dict[str, str]
) -> pd.DataFrame:
    """Add MIC3 cost shifts to Steel-iq plant rows (parallel shift: one delta per region).

    `deltas` has columns remind_region, delta_eur_per_t (one track, route group and fit year).
    Every row whose iso3 maps (via `iso3_to_region`) to a remind_region in `deltas` gets that
    region's delta; all other rows are returned unchanged.
    """
    lookup = deltas.set_index("remind_region")["delta_eur_per_t"]
    shift = rows["iso3"].map(iso3_to_region).map(lookup).fillna(0.0)
    out = rows.copy()
    out["production_cost_eur_per_t"] = pd.to_numeric(out["production_cost_eur_per_t"]) + shift
    return out


def _build_mic3_tracks(
    steel_iq: pd.DataFrame,
    mic3_deltas: pd.DataFrame,
    base_selected_rows: list[dict],
    base_fit_rows: list[dict],
    targets: QuantityTargets,
    region_type: str,
    region_col: str,
    route_group: str,
) -> tuple[list[dict], list[dict]]:
    """Fit every MIC3 track: MIC3_BASE_SCENARIO plant rows plus each (track, fit year) shift for
    this route group, re-laddered and refitted. Regions with no shifted plant get
    a copy of the MIC3_BASE_SCENARIO rows, so every track covers every region."""
    base_mode = f"steel-iq_{MIC3_BASE_SCENARIO}"
    base_rows = steel_iq[steel_iq["mode"] == base_mode]
    if base_rows.empty:
        raise ValueError(f"MIC3 tracks need Steel-iq mode {base_mode!r}, not found in A_11a input")
    if "iso3" not in base_rows.columns:
        raise KeyError("MIC3 tracks need column 'iso3' in the A_11a input")

    # Same functional form as the unshifted curve, so a track differs from baseline_2026 by
    # the MIC3 shift only, not by a switch of form (which would matter in extrapolation).
    keep_base_model = bool(MIC3_CONFIG.get("keep_base_fit_model", True))
    region_map = pd.read_csv(P.REGION_MAP_RAW, usecols=["iso3", "RegionCode"])
    iso3_to_region = dict(zip(region_map["iso3"], region_map["RegionCode"]))
    # target groups (e.g. total) reuse the plants, and so the cost shifts, of their source group
    delta_group = TARGET_GROUPS.get(route_group, route_group)
    deltas = mic3_deltas[mic3_deltas["route_group"] == delta_group]
    if deltas.empty:
        raise ValueError(f"No MIC3 deltas for route group {delta_group!r}")

    shifted_iso3 = {i for i, r in iso3_to_region.items() if r in set(deltas["remind_region"])}
    shifted_regions = sorted(
        base_rows.loc[base_rows["iso3"].isin(shifted_iso3), region_col].astype(str).unique()
    )
    base_x_max = {}
    for region, region_df in _prepare_steel_iq_prices(base_rows, region_col).groupby(region_col):
        base_x_max[str(region)] = float(region_df["steel_iq_cumulative_supply_Mt"].max())
    base_model = {
        (r[region_col], r["year"]): r["selected_fit_model"]
        for r in base_selected_rows
        if r["scenario"] == MIC3_BASE_SCENARIO
    }

    fit_rows: list[dict] = []
    selected_rows: list[dict] = []
    for track, track_deltas in deltas.groupby("track", sort=False):
        for fit_year, year_deltas in track_deltas.groupby("fit_year", sort=False):
            shifted = apply_mic3_shift(base_rows, year_deltas, iso3_to_region)
            ladder = _prepare_steel_iq_prices(shifted, region_col)
            for region in shifted_regions:
                region_df = ladder[ladder[region_col].astype(str) == region].sort_values(
                    "total_cost_eur_per_t"
                )
                x = region_df["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)
                y = region_df["total_cost_eur_per_t"].to_numpy(dtype=float)
                base = base_model.get((region, str(fit_year)))
                force = base if keep_base_model else None
                if fit_year == "baseline":
                    # MIC3 only shifts costs: same quantity targets as MIC3_BASE_SCENARIO
                    x_fit = _rebase_baseline_x(
                        x, targets, MIC3_BASE_SCENARIO, region_type, region, route_group, track
                    )
                    result = _fit_and_select(
                        x_fit,
                        y,
                        region_type,
                        region,
                        region_col,
                        route_group,
                        track,
                        "baseline",
                        force,
                    )
                else:
                    result = _fit_projected_year(
                        x,
                        y,
                        base_x_max[region],
                        targets,
                        MIC3_BASE_SCENARIO,
                        int(fit_year),
                        region_type,
                        region,
                        region_col,
                        route_group,
                        track,
                        force,
                    )
                if result is None:
                    continue
                fits, selected = result
                fit_rows.extend(fits)
                if selected is None:
                    continue
                selected_rows.append(selected)
                if "forced" in selected["selection_trace"]:
                    print(
                        f"[MIC3] {track} {region_type} {region} {route_group} {fit_year}: kept "
                        f"{base} from {MIC3_BASE_SCENARIO} ({selected['selection_trace'].split(';')[0]})"
                    )
                elif base is not None and base != selected["selected_fit_model"]:
                    print(
                        f"[MIC3] {track} {region_type} {region} {route_group} {fit_year}: selected "
                        f"{selected['selected_fit_model']} (base {MIC3_BASE_SCENARIO}: {base})"
                    )

        for rows, out in ((base_selected_rows, selected_rows), (base_fit_rows, fit_rows)):
            out.extend(
                {**r, "scenario": track}
                for r in rows
                if r["scenario"] == MIC3_BASE_SCENARIO and r[region_col] not in shifted_regions
            )
    print(
        f"[MIC3] {region_type} {route_group}: {deltas['track'].nunique()} tracks, shifted regions "
        f"{shifted_regions}, other regions copied from {MIC3_BASE_SCENARIO}"
    )
    return fit_rows, selected_rows


def process_steel_iq_supply_curve_selection(
    steel_iq_input: Path,
    a5b_input: Path,
    fit_summary_output: Path,
    selected_fit_output: Path,
    region_type: str,
    route_group: str,
    mic3_deltas: Path | None = None,
    capacity_inputs: dict[str, Path] | None = None,
    combined_parts: dict[str, Path] | None = None,
    merged_ladder: dict[str, dict[str, Path]] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`merged_ladder` (route_group combined, combined_method merged_ladder): {"fits": the
    fossil_unabated/scrap_eaf selected-fit parquets, "csvs": their A_11a CSVs}; see
    apply_merged_ladder_combined.
    `capacity_inputs` (quantity_basis steel_iq_capacity only): paths keyed combined_csv,
    a5b_raw, a5d_trace, available_scrap, worldsteel -- see build_capacity_plan.
    `combined_parts` (route_group combined, config steel_iq.projection.combined_from_parts): the
    selected-fit parquets of fossil_unabated and scrap_eaf. The combined curves are then their
    horizontal sum (derive_combined_from_parts) -- the combined plant ladder, its quantity target
    and its MIC3 cost shift are not used."""
    region_col = REGION_COL[region_type]
    if combined_parts is not None:
        if route_group != "combined":
            raise ValueError(
                f"combined_parts is only valid for route_group 'combined', got {route_group!r}"
            )
        missing = [
            g
            for g in COMBINED_PARTS
            if g not in combined_parts or not Path(combined_parts[g]).exists()
        ]
        if missing:
            raise FileNotFoundError(
                f"combined_from_parts: selected-fit file(s) of {missing} not found"
            )
        fit_summary_rows, selected_fit_rows = derive_combined_from_parts(
            combined_parts, region_type, region_col
        )
        return _write_selection_outputs(
            fit_summary_rows,
            selected_fit_rows,
            region_type,
            region_col,
            route_group,
            fit_summary_output,
            selected_fit_output,
        )

    steel_iq_input = Path(steel_iq_input)
    a5b_input = Path(a5b_input)
    if not steel_iq_input.exists():
        raise FileNotFoundError(f"Steel-iq input not found: {steel_iq_input}")
    if not a5b_input.exists():
        raise FileNotFoundError(f"A_5b input not found: {a5b_input}")

    steel_iq = pd.read_csv(steel_iq_input)
    if region_col not in steel_iq.columns:
        raise KeyError(
            f"Region column '{region_col}' not found in Steel-iq data. "
            f"Available: {list(steel_iq.columns)}"
        )

    capacity_inputs = capacity_inputs or {}
    plant_factors = None
    if QUANTITY_BASIS == "steel_iq_capacity" and BASELINE_ADJUSTMENT == "country_reconciliation":
        if "reconciliation" not in capacity_inputs:
            raise ValueError(
                "baseline_adjustment country_reconciliation needs the A_11e country table "
                "(--capacity-reconciliation)"
            )
        # every plant row (all modes, so also the MIC3 base rows) scaled by its A_11e factor
        plant_factors = load_plant_factors(capacity_inputs["reconciliation"], region_type)
        steel_iq = apply_plant_factors(steel_iq, plant_factors, region_col)

    ladder = _prepare_steel_iq_prices(steel_iq, region_col)

    scenario_name = REMIND_CONFIG["default"][0]
    if QUANTITY_BASIS == "steel_iq_capacity":
        required = {"combined_csv", "a5b_raw", "a5d_trace", "available_scrap"}
        if BASELINE_ADJUSTMENT == "worldsteel_floor":
            required.add("worldsteel")
        missing = required.difference(capacity_inputs)
        if missing:
            raise ValueError(
                f"quantity_basis steel_iq_capacity needs the capacity inputs {sorted(missing)} "
                f"(--capacity-steel-iq-combined/--a5b-raw/--a5d-trace/--available-scrap/--worldsteel)"
            )
        capacity_rows = pd.read_csv(capacity_inputs["combined_csv"])
        if plant_factors is not None:
            capacity_rows = apply_plant_factors(capacity_rows, plant_factors, region_col)
        plan = build_capacity_plan(
            capacity_rows,
            region_type,
            a5b_input,
            capacity_inputs["a5b_raw"],
            capacity_inputs["a5d_trace"],
            capacity_inputs["available_scrap"],
            capacity_inputs.get("worldsteel"),
            scenario_name,
        )
        plan_path = (
            Path(fit_summary_output).parent
            / f"A_11d_steel_iq_capacity_plan_{region_type}_{route_group}.parquet"
        )
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        plan.to_parquet(plan_path, index=False)
        print(f"Wrote {len(plan):,} rows to {plan_path}")
        targets = QuantityTargets(
            plan=plan.set_index(["scenario", "region", "year"])[PLAN_COLUMN[route_group]],
            label="Steel-iq capacity plan",
        )
    else:
        targets = QuantityTargets(
            a5b_lookup=_load_a5b_lookup(a5b_input, region_type, route_group, scenario_name),
            label=f"A_5b {scenario_name}",
        )

    fit_summary_rows: list[dict] = []
    selected_fit_rows: list[dict] = []
    base_curves: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}

    for (mode, region), region_df in ladder.groupby(["mode", region_col], dropna=False):
        region_df = region_df.sort_values("total_cost_eur_per_t")
        x = region_df["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)
        y = region_df["total_cost_eur_per_t"].to_numpy(dtype=float)
        if len(x) < 2 or float(np.max(x)) <= float(np.min(x)):
            print(
                f"[WARN] Skipping mode={mode} region={region}: fewer than 2 distinct supply "
                f"points (n={len(region_df)} rows), cannot fit a supply curve."
            )
            continue

        scenario = str(mode).replace("steel-iq_", "", 1)
        # remind_production basis (below); with steel_iq_capacity the baseline target is the
        # (floored) Steel-iq capacity itself, so the same rebase leaves x unchanged unless floored.
        # Steel-iq's own x-scale is raw plant CAPACITY (kt/y summed), which is a materially
        # different quantity from REMIND's reported PRODUCTION for the same region/year -- e.g.
        # MEA's Steel-iq capacity is ~2.2x its REMIND 2025 production, REF's ~2.2x, reflecting
        # real regional over-capacity, not a data error. Left alone, the "baseline"/today curve
        # would silently mix a capacity-scale quantity axis with a production-scale target axis
        # for every future year -- confusing to compare (a naive year-over-year growth rate off
        # the raw baseline mixes REMIND's real growth with this one-off capacity/production gap).
        # The future-year (2030-2050) curves are mathematically unaffected either way (their
        # target always fixes their own endpoint regardless of what denominator got used along
        # the way -- g*x_max cancels out), so only the baseline curve itself needs rebasing here:
        # scale it so ITS OWN max lines up with REMIND's BASELINE_YEAR production target, using
        # the exact same g=target/x_max mechanism as every other year, rather than reporting it
        # unscaled.
        x_baseline_fit = _rebase_baseline_x(
            x, targets, scenario, region_type, str(region), route_group, mode
        )

        fit_rows, selected_row = _fit_and_select(
            x_baseline_fit,
            y,
            region_type,
            str(region),
            region_col,
            route_group,
            scenario,
            "baseline",
        )
        fit_summary_rows.extend(fit_rows)
        if selected_row is not None:
            selected_fit_rows.append(selected_row)

        if scenario in PROJECTION_BASE_MODES:
            # Future-year stretching keeps using the RAW (unrebased) ladder -- g_year =
            # target_year / x_max_raw already gives an x_proj whose max exactly equals
            # target_year regardless of this baseline rebase, so re-deriving it from the
            # rebased ladder would be redundant, not different (see note above).
            base_curves[(scenario, str(region))] = (x, y)

    for (base_scenario, region), (x_base, y_base) in base_curves.items():
        x_max = float(np.max(x_base))
        for year in PROJECTION_YEARS:
            result = _fit_projected_year(
                x_base,
                y_base,
                x_max,
                targets,
                base_scenario,
                year,
                region_type,
                region,
                region_col,
                route_group,
                base_scenario,
            )
            if result is None:
                continue
            fit_rows, selected_row = result
            fit_summary_rows.extend(fit_rows)
            if selected_row is not None:
                selected_fit_rows.append(selected_row)

    if mic3_deltas is not None:
        mic3_fit_rows, mic3_selected_rows = _build_mic3_tracks(
            steel_iq,
            pd.read_csv(mic3_deltas, dtype={"fit_year": str}),
            selected_fit_rows,
            fit_summary_rows,
            targets,
            region_type,
            region_col,
            route_group,
        )
        fit_summary_rows.extend(mic3_fit_rows)
        selected_fit_rows.extend(mic3_selected_rows)

    if merged_ladder is not None:
        if route_group != "combined":
            raise ValueError(
                f"merged_ladder is only valid for route_group 'combined', got {route_group!r}"
            )
        fit_summary_rows, selected_fit_rows = apply_merged_ladder_combined(
            fit_summary_rows,
            selected_fit_rows,
            merged_ladder["fits"],
            merged_ladder["csvs"],
            plant_factors,
            region_type,
            region_col,
        )

    return _write_selection_outputs(
        fit_summary_rows,
        selected_fit_rows,
        region_type,
        region_col,
        route_group,
        fit_summary_output,
        selected_fit_output,
    )


def _write_selection_outputs(
    fit_summary_rows: list[dict],
    selected_fit_rows: list[dict],
    region_type: str,
    region_col: str,
    route_group: str,
    fit_summary_output: Path,
    selected_fit_output: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sort, complete the flat-ladder rows and write fit_summary + selected_fit."""
    if not selected_fit_rows:
        raise ValueError(
            f"No regions with a usable (multi-point) Steel-iq supply curve for "
            f"region_type={region_type}, route_group={route_group}."
        )

    sort_cols = ["region_mapping", region_col, "route_group", "scenario", "year"]
    fit_summary_df = (
        pd.DataFrame(fit_summary_rows).sort_values(sort_cols + ["fit_model"]).reset_index(drop=True)
    )
    selected_fit_df = pd.DataFrame(selected_fit_rows).sort_values(sort_cols).reset_index(drop=True)
    selected_fit_df = fill_flat_ladder_rows(selected_fit_df)

    fit_summary_output = Path(fit_summary_output)
    fit_summary_output.parent.mkdir(parents=True, exist_ok=True)
    fit_summary_df.to_parquet(fit_summary_output, index=False)

    selected_fit_output = Path(selected_fit_output)
    selected_fit_output.parent.mkdir(parents=True, exist_ok=True)
    selected_fit_df.to_parquet(selected_fit_output, index=False)

    return fit_summary_df, selected_fit_df


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Fit all candidate Steel-iq supply-curve functional forms, select the best one per "
            "the hierarchy of preferences, and build REMIND/ATLAS future-year projected curves."
        )
    )
    parser.add_argument(
        "steel_iq_input", type=Path, help="Path to merged Steel-iq CSV (A_11a output)"
    )
    parser.add_argument(
        "a5b_input", type=Path, help="Path to the region-type-appropriate A_5b parquet"
    )
    parser.add_argument("fit_summary_output", type=Path, help="Path to output fit_summary parquet")
    parser.add_argument(
        "selected_fit_output", type=Path, help="Path to output selected_fit parquet"
    )
    parser.add_argument(
        "selected_fit_output_ext",
        type=Path,
        help="Path to output selected_fit parquet (ATLAS-Trade)",
    )
    parser.add_argument("--region-type", type=str, required=True, choices=["REMIND", "ATLAS"])
    parser.add_argument(
        "--route-group",
        type=str,
        required=True,
        choices=sorted(set(STEEL_IQ_CONFIG.get("route_groups", {})) | set(TARGET_GROUPS)),
    )
    parser.add_argument(
        "--mic3-deltas",
        type=Path,
        default=None,
        help="Optional A_12a MIC3 cost-shift CSV; adds one mic3_* scenario track per config.yaml mic3.tracks",
    )
    # quantity_basis steel_iq_capacity only (see build_capacity_plan)
    cap = parser.add_argument_group("capacity basis inputs")
    cap.add_argument(
        "--capacity-steel-iq-combined",
        dest="combined_csv",
        type=Path,
        help="A_11a combined CSV of this region type (both routes + technology)",
    )
    cap.add_argument(
        "--a5b-raw", dest="a5b_raw", type=Path, help="Uncapped A_5b parquet of this region type"
    )
    cap.add_argument(
        "--a5d-trace", dest="a5d_trace", type=Path, help="A_5d capping trace (SCRAP_EAF bounds)"
    )
    cap.add_argument(
        "--available-scrap",
        dest="available_scrap",
        type=Path,
        help="A_6d available scrap parquet of this region type",
    )
    cap.add_argument(
        "--worldsteel",
        dest="worldsteel",
        type=Path,
        help="A_4 categorised production parquet of this region type (baseline_adjustment worldsteel_floor)",
    )
    cap.add_argument(
        "--capacity-reconciliation",
        dest="reconciliation",
        type=Path,
        help="A_11e per-country table of this region type (baseline_adjustment country_reconciliation)",
    )
    parser.add_argument(
        "--combined-from-parts",
        nargs=2,
        type=Path,
        default=None,
        metavar=("FOSSIL_UNABATED_FIT", "SCRAP_EAF_FIT"),
        help="route group combined only: selected-fit parquets of fossil_unabated and scrap_eaf; "
        "the combined curves become their horizontal sum (config steel_iq.projection.combined_from_parts)",
    )
    parser.add_argument(
        "--merged-ladder",
        nargs=4,
        type=Path,
        default=None,
        metavar=("FOSSIL_UNABATED_FIT", "SCRAP_EAF_FIT", "FOSSIL_UNABATED_CSV", "SCRAP_EAF_CSV"),
        help="route group combined only: selected-fit parquets and A_11a CSVs of fossil_unabated "
        "and scrap_eaf; combined curves are refitted to the merged part ladders (config "
        "steel_iq.projection.combined_method merged_ladder)",
    )
    args = parser.parse_args()
    merged_ladder = (
        {
            "fits": dict(zip(COMBINED_PARTS, args.merged_ladder[:2])),
            "csvs": dict(zip(COMBINED_PARTS, args.merged_ladder[2:])),
        }
        if args.merged_ladder
        else None
    )
    combined_parts = (
        dict(zip(COMBINED_PARTS, args.combined_from_parts)) if args.combined_from_parts else None
    )
    capacity_inputs = {
        k: getattr(args, k)
        for k in (
            "combined_csv",
            "a5b_raw",
            "a5d_trace",
            "available_scrap",
            "worldsteel",
            "reconciliation",
        )
        if getattr(args, k) is not None
    }

    fit_summary, selected_fit = process_steel_iq_supply_curve_selection(
        steel_iq_input=args.steel_iq_input,
        a5b_input=args.a5b_input,
        fit_summary_output=args.fit_summary_output,
        selected_fit_output=args.selected_fit_output,
        region_type=args.region_type,
        route_group=args.route_group,
        mic3_deltas=args.mic3_deltas,
        capacity_inputs=capacity_inputs,
        combined_parts=combined_parts,
        merged_ladder=merged_ladder,
    )

    if args.selected_fit_output_ext != args.selected_fit_output:
        args.selected_fit_output_ext.parent.mkdir(parents=True, exist_ok=True)
        selected_fit.to_parquet(args.selected_fit_output_ext, index=False)

    print(f"Wrote {len(fit_summary):,} rows to {args.fit_summary_output}")
    print(f"Wrote {len(selected_fit):,} rows to {args.selected_fit_output}")
    print(f"Wrote {len(selected_fit):,} rows to {args.selected_fit_output_ext}")


if __name__ == "__main__":
    main()
