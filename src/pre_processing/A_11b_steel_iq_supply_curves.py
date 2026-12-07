"""Build REMIND/ATLAS grey steel supply curves from Steel-iq prices and capacities,
then stretch to Worldsteel production.

Mirrors A_9b_gsct_supply_curves.py's WorldSteel-anchoring and curve-fitting approach, but is
sourced from the merged Steel-iq CSV (A_11a) instead of GSCT. For each region, this script:
1) Uses Steel-iq prices as the price ladder (ascending) and Steel-iq cumulative capacity as
   quantity.
2) Fits linear, exponential, and sigma curves (OLS) to the Steel-iq points.
3) Maps every Steel-iq price to an implied quantity on each fitted curve.
4) Stretches implied quantities from the Steel-iq maximum to Worldsteel q_max.

Unlike GSCT/A_9b, no synthetic backfill is applied for missing regions: Steel-iq's REMIND
coverage is already complete for every route_group, and GSCT/A_9b never backfilled ATLAS regions
either, so a region genuinely absent from a given route_group (e.g. ATLAS CAM in a
fossil_unabated-only run) is simply absent from this run's output rather than synthesised.

This is Stage A_11b of the ATLAS-Trade data pipeline.
Uses Approach B: loads config.yaml directly in the script.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.optimize import minimize

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

# Add repo root to path (for config and utils)
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_11_steel_iq_utils_curve_fitting import (  # noqa: E402
    _prepare_steel_iq_prices,
)

# Load config directly (Approach B)
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

STEEL_IQ_CONFIG = CONFIG.get("steel_iq", {})


def _canonical_category(value: object) -> str:
    text = "" if pd.isna(value) else str(value)
    norm = "".join(ch.lower() for ch in text if ch.isalnum())
    match = re.fullmatch(r"p0*([0-9]+)(.*)", norm)
    if not match:
        return norm
    number = int(match.group(1))
    tail = match.group(2)
    return f"p{number:02d}{tail}"


def _prepare_worldsteel_qmax(
    worldsteel: pd.DataFrame,
    category: str,
    year: int,
    qmax_multiplier: float,
    qmax_source: str,
    region_col: str,
) -> pd.DataFrame:
    """Prepare Worldsteel q_max values by region."""
    required = {"Year", region_col, "category", "quantity"}
    missing = required.difference(worldsteel.columns)
    if missing:
        raise KeyError(f"Missing columns in Worldsteel input: {sorted(missing)}")

    data = worldsteel.copy()
    data["Year"] = pd.to_numeric(data["Year"], errors="coerce")
    data["quantity"] = pd.to_numeric(data["quantity"], errors="coerce")
    data["category_key"] = data["category"].map(_canonical_category)

    wanted = _canonical_category(category)
    if qmax_source == "production_year":
        subset = data[(data["Year"] == year) & (data["category_key"] == wanted)].copy()
        if subset.empty:
            raise ValueError(f"No Worldsteel rows found for year={year} and category={category}.")

        qmax = subset.groupby(region_col, as_index=False).agg(
            worldsteel_quantity_kt=("quantity", "sum")
        )
        qmax["q_max_source"] = f"production_{year}"
    elif qmax_source == "production_max":
        subset = data[data["category_key"] == wanted].copy()
        if subset.empty:
            raise ValueError(f"No Worldsteel rows found for category={category}.")

        qmax = subset.groupby(region_col, as_index=False).agg(
            worldsteel_quantity_kt=("quantity", "max")
        )
        qmax["q_max_source"] = "production_max"
    else:
        raise ValueError(f"Unsupported qmax_source: {qmax_source}")

    qmax["q_max_base_Mt"] = qmax["worldsteel_quantity_kt"] / 1000.0
    qmax["q_max_multiplier"] = float(qmax_multiplier)
    qmax["q_max_Mt"] = qmax["q_max_base_Mt"] * qmax["q_max_multiplier"]
    return qmax


def _sigma_s(x: np.ndarray, k: float, m: float) -> np.ndarray:
    z = np.clip(-k * (x - m), -700, 700)
    return 1.0 / (1.0 + np.exp(z))


def _sigma_inverse_price_to_q(
    prices: np.ndarray,
    p_min: float,
    p_max: float,
    q_min: float,
    q_max: float,
    k: float,
    m: float,
) -> np.ndarray:
    s_min = float(_sigma_s(np.array([q_min]), k, m)[0])
    s_max = float(_sigma_s(np.array([q_max]), k, m)[0])
    denom = s_max - s_min
    if not np.isfinite(denom) or abs(denom) < 1e-12:
        return np.full_like(prices, np.nan, dtype=float)

    r = (prices - p_min) / max(p_max - p_min, 1e-12)
    r = np.clip(r, 0.0, 1.0)
    s_target = s_min + r * denom
    s_target = np.clip(s_target, 1e-12, 1.0 - 1e-12)
    return m - np.log((1.0 / s_target) - 1.0) / k


def _stretch_quantity(
    q_pre: np.ndarray, q_min: float, q_steel_iq_max: float, q_worldsteel_max: float
) -> np.ndarray:
    span_steel_iq = q_steel_iq_max - q_min
    span_worldsteel = q_worldsteel_max - q_min
    if not np.isfinite(span_steel_iq) or span_steel_iq <= 1e-12:
        return np.full_like(q_pre, np.nan, dtype=float)
    scale = span_worldsteel / span_steel_iq
    return q_min + (q_pre - q_min) * scale


def _solve_sigma_params(
    prices: np.ndarray, supply_q: np.ndarray, q_min: float, q_steel_iq_max: float
) -> tuple[float, float, float]:
    p_min = float(np.nanmin(prices))
    p_max = float(np.nanmax(prices))

    span = max(q_steel_iq_max - q_min, 1e-6)
    k0 = 6.0 / span
    m0 = 0.5 * (q_min + q_steel_iq_max)

    def objective(theta: np.ndarray) -> float:
        log_k, m = float(theta[0]), float(theta[1])
        k = float(np.exp(log_k))
        q_hat = _sigma_inverse_price_to_q(prices, p_min, p_max, q_min, q_steel_iq_max, k, m)
        valid = np.isfinite(q_hat) & np.isfinite(supply_q)
        if valid.sum() == 0:
            return 1e20
        err = q_hat[valid] - supply_q[valid]
        return float(np.mean(err**2))

    bounds = [
        (np.log(1e-6), np.log(1e3)),
        (q_min - 0.5 * span, q_steel_iq_max + 0.5 * span),
    ]
    result = minimize(
        objective,
        x0=np.array([np.log(k0), m0], dtype=float),
        method="L-BFGS-B",
        bounds=bounds,
    )

    if not result.success:
        return k0, m0, float(objective(np.array([np.log(k0), m0], dtype=float)))

    best_k = float(np.exp(result.x[0]))
    best_m = float(result.x[1])
    return best_k, best_m, float(result.fun)


def _build_region_curves(
    region_df: pd.DataFrame,
    q_max_Mt: float,
    q_max_base_Mt: float,
    q_max_multiplier: float,
    q_max_source: str,
    year: int,
    category: str,
    route_group: str,
    region_col: str,
    mode: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build supply curves for a single (mode, region) pair."""
    region = str(region_df[region_col].iloc[0])
    # Two-key sort: the Mt=0 anchor ties on price with the cheapest real plant, and must sort
    # first (lowest cumulative supply) rather than relying on sort stability.
    region_df = region_df.sort_values(
        ["total_cost_eur_per_t", "steel_iq_cumulative_supply_Mt"]
    ).copy()

    prices = region_df["total_cost_eur_per_t"].to_numpy(dtype=float)
    supply_q = region_df["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)

    p_min = float(prices[0])
    p_max = float(prices[-1])
    q_min = float(supply_q[0])
    q_steel_iq_max = float(supply_q[-1])
    q_max = float(q_max_Mt)

    if not np.isfinite(q_max) or q_max <= q_min:
        raise ValueError(
            f"Region {region}: worldsteel q_max_Mt={q_max:.6g} must be greater than q_min_Mt={q_min:.6g}."
        )

    if q_steel_iq_max <= q_min:
        raise ValueError(
            f"Region {region}: Steel-iq q_max_Mt={q_steel_iq_max:.6g} must be greater than q_min_Mt={q_min:.6g}."
        )

    stretch_factor = (q_max - q_min) / (q_steel_iq_max - q_min)

    common = {
        "mode": mode,
        region_col: region,
        "year": int(year),
        "category": category,
        "route_group": route_group,
    }

    rows: list[dict[str, float | int | str]] = []
    params: list[dict[str, float | int | str]] = []

    # Linear OLS on Steel-iq points, then stretch quantity axis to Worldsteel q_max.
    if len(supply_q) >= 2:
        slope, intercept = np.polyfit(supply_q, prices, 1)
        slope = float(slope)
        intercept = float(intercept)
    else:
        slope = np.nan
        intercept = np.nan
    q_linear_pre = (
        (prices - intercept) / slope
        if np.isfinite(slope) and abs(slope) > 1e-12
        else np.full_like(prices, np.nan)
    )
    q_linear = _stretch_quantity(q_linear_pre, q_min, q_steel_iq_max, q_max)

    for rank, price, q in zip(region_df["price_rank"], prices, q_linear):
        rows.append(
            {
                **common,
                "fit_model": "linear",
                "price_rank": int(rank),
                "total_cost_eur_per_t": float(price),
                "implied_supply_Mt": float(q),
                "implied_supply_kt_y": float(q) * 1000.0,
                "steel_iq_cumulative_supply_Mt": float(
                    region_df.loc[
                        region_df["price_rank"] == rank, "steel_iq_cumulative_supply_Mt"
                    ].iloc[0]
                ),
                "q_min_anchor_Mt": q_min,
                "q_max_anchor_Mt": q_max,
                "q_steel_iq_max_Mt": q_steel_iq_max,
                "stretch_factor": float(stretch_factor),
                "q_max_base_Mt": float(q_max_base_Mt),
                "q_max_multiplier": float(q_max_multiplier),
                "q_max_source": str(q_max_source),
                "p_min_anchor_eur_per_t": p_min,
                "p_max_anchor_eur_per_t": p_max,
            }
        )

    params.append(
        {
            **common,
            "fit_model": "linear",
            "n_price_points": int(len(prices)),
            "q_min_anchor_Mt": q_min,
            "q_max_anchor_Mt": q_max,
            "q_steel_iq_max_Mt": q_steel_iq_max,
            "stretch_factor": float(stretch_factor),
            "q_max_base_Mt": float(q_max_base_Mt),
            "q_max_multiplier": float(q_max_multiplier),
            "q_max_source": str(q_max_source),
            "p_min_anchor_eur_per_t": p_min,
            "p_max_anchor_eur_per_t": p_max,
            "linear_slope_eur_per_t_per_Mt": float(slope),
            "linear_intercept_eur_per_t": float(intercept),
            "exp_scale": np.nan,
            "exp_rate": np.nan,
            "sigma_steepness": np.nan,
            "sigma_midpoint_Mt": np.nan,
            "sigma_objective_mse": np.nan,
        }
    )

    # Exponential OLS on Steel-iq points via log(price) = alpha + beta * q.
    valid_exp_fit = np.isfinite(supply_q) & np.isfinite(prices) & (prices > 0)
    if valid_exp_fit.sum() >= 2:
        exp_rate, exp_log_scale = np.polyfit(
            supply_q[valid_exp_fit], np.log(prices[valid_exp_fit]), 1
        )
        exp_rate = float(exp_rate)
        exp_scale = float(np.exp(exp_log_scale))
        if (
            np.isfinite(exp_rate)
            and abs(exp_rate) > 1e-12
            and np.isfinite(exp_scale)
            and exp_scale > 0
        ):
            q_exp_pre = np.log(np.maximum(prices, 1e-12) / exp_scale) / exp_rate
        else:
            q_exp_pre = np.full_like(prices, np.nan)
    else:
        exp_scale = np.nan
        exp_rate = np.nan
        q_exp_pre = np.full_like(prices, np.nan)
    q_exp = _stretch_quantity(q_exp_pre, q_min, q_steel_iq_max, q_max)

    for rank, price, q in zip(region_df["price_rank"], prices, q_exp):
        rows.append(
            {
                **common,
                "fit_model": "exp",
                "price_rank": int(rank),
                "total_cost_eur_per_t": float(price),
                "implied_supply_Mt": float(q),
                "implied_supply_kt_y": float(q) * 1000.0,
                "steel_iq_cumulative_supply_Mt": float(
                    region_df.loc[
                        region_df["price_rank"] == rank, "steel_iq_cumulative_supply_Mt"
                    ].iloc[0]
                ),
                "q_min_anchor_Mt": q_min,
                "q_max_anchor_Mt": q_max,
                "q_steel_iq_max_Mt": q_steel_iq_max,
                "stretch_factor": float(stretch_factor),
                "q_max_base_Mt": float(q_max_base_Mt),
                "q_max_multiplier": float(q_max_multiplier),
                "q_max_source": str(q_max_source),
                "p_min_anchor_eur_per_t": p_min,
                "p_max_anchor_eur_per_t": p_max,
            }
        )

    params.append(
        {
            **common,
            "fit_model": "exp",
            "n_price_points": int(len(prices)),
            "q_min_anchor_Mt": q_min,
            "q_max_anchor_Mt": q_max,
            "q_steel_iq_max_Mt": q_steel_iq_max,
            "stretch_factor": float(stretch_factor),
            "q_max_base_Mt": float(q_max_base_Mt),
            "q_max_multiplier": float(q_max_multiplier),
            "q_max_source": str(q_max_source),
            "p_min_anchor_eur_per_t": p_min,
            "p_max_anchor_eur_per_t": p_max,
            "linear_slope_eur_per_t_per_Mt": np.nan,
            "linear_intercept_eur_per_t": np.nan,
            "exp_scale": float(exp_scale) if np.isfinite(exp_scale) else np.nan,
            "exp_rate": float(exp_rate) if np.isfinite(exp_rate) else np.nan,
            "sigma_steepness": np.nan,
            "sigma_midpoint_Mt": np.nan,
            "sigma_objective_mse": np.nan,
        }
    )

    # Sigma OLS on Steel-iq points, then stretch quantity axis to Worldsteel q_max.
    k, m, sigma_obj = _solve_sigma_params(prices, supply_q, q_min, q_steel_iq_max)
    q_sigma_pre = _sigma_inverse_price_to_q(prices, p_min, p_max, q_min, q_steel_iq_max, k, m)
    q_sigma = _stretch_quantity(q_sigma_pre, q_min, q_steel_iq_max, q_max)

    for rank, price, q in zip(region_df["price_rank"], prices, q_sigma):
        rows.append(
            {
                **common,
                "fit_model": "sigma",
                "price_rank": int(rank),
                "total_cost_eur_per_t": float(price),
                "implied_supply_Mt": float(q),
                "implied_supply_kt_y": float(q) * 1000.0,
                "steel_iq_cumulative_supply_Mt": float(
                    region_df.loc[
                        region_df["price_rank"] == rank, "steel_iq_cumulative_supply_Mt"
                    ].iloc[0]
                ),
                "q_min_anchor_Mt": q_min,
                "q_max_anchor_Mt": q_max,
                "q_steel_iq_max_Mt": q_steel_iq_max,
                "stretch_factor": float(stretch_factor),
                "q_max_base_Mt": float(q_max_base_Mt),
                "q_max_multiplier": float(q_max_multiplier),
                "q_max_source": str(q_max_source),
                "p_min_anchor_eur_per_t": p_min,
                "p_max_anchor_eur_per_t": p_max,
            }
        )

    params.append(
        {
            **common,
            "fit_model": "sigma",
            "n_price_points": int(len(prices)),
            "q_min_anchor_Mt": q_min,
            "q_max_anchor_Mt": q_max,
            "q_steel_iq_max_Mt": q_steel_iq_max,
            "stretch_factor": float(stretch_factor),
            "q_max_base_Mt": float(q_max_base_Mt),
            "q_max_multiplier": float(q_max_multiplier),
            "q_max_source": str(q_max_source),
            "p_min_anchor_eur_per_t": p_min,
            "p_max_anchor_eur_per_t": p_max,
            "linear_slope_eur_per_t_per_Mt": np.nan,
            "linear_intercept_eur_per_t": np.nan,
            "exp_scale": np.nan,
            "exp_rate": np.nan,
            "sigma_steepness": float(k),
            "sigma_midpoint_Mt": float(m),
            "sigma_objective_mse": float(sigma_obj),
        }
    )

    return pd.DataFrame(rows), pd.DataFrame(params)


def process_worldsteel_anchored_curves(
    steel_iq_input: Path,
    worldsteel_input: Path,
    points_output: Path,
    params_output: Path,
    region_type: str,
    route_group: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Process Steel-iq supply curves anchored to WorldSteel production."""
    category = STEEL_IQ_CONFIG["category"]
    qmax_multiplier = STEEL_IQ_CONFIG["qmax_multiplier"]
    qmax_source = STEEL_IQ_CONFIG["qmax_source"]

    steel_iq_input = Path(steel_iq_input)
    worldsteel_input = Path(worldsteel_input)

    if not steel_iq_input.exists():
        raise FileNotFoundError(f"Steel-iq input not found: {steel_iq_input}")
    if not worldsteel_input.exists():
        raise FileNotFoundError(f"Worldsteel input not found: {worldsteel_input}")

    # Determine region column based on region_type
    region_col = "ATLAS_CODE" if region_type == "ATLAS" else "remind_region"

    steel_iq = pd.read_csv(steel_iq_input)
    worldsteel = pd.read_parquet(worldsteel_input)

    if region_col not in steel_iq.columns:
        available_cols = list(steel_iq.columns)
        raise KeyError(
            f"Region column '{region_col}' not found in Steel-iq data. Available: {available_cols}"
        )
    if steel_iq.empty or "year" not in steel_iq.columns:
        raise ValueError("Steel-iq input has no rows or no 'year' column.")

    years = sorted(int(y) for y in steel_iq["year"].dropna().unique())
    if not years:
        raise ValueError("Steel-iq input has no valid 'year' values.")

    price_ladder = _prepare_steel_iq_prices(steel_iq, region_col)

    # For worldsteel, the region column is always named 'region' (regardless of region_type)
    # but it contains the actual region codes:
    # - For REMIND: contains REMIND region codes (to merge with Steel-iq's remind_region)
    # - For ATLAS: contains ATLAS_CODE values (to merge with Steel-iq's ATLAS_CODE)
    ws_region_col = "region"
    if ws_region_col not in worldsteel.columns:
        available_cols = list(worldsteel.columns)
        raise KeyError(
            f"Region column '{ws_region_col}' not found in Worldsteel data. Available: {available_cols}"
        )

    # One qmax table per year present in the input (modes/scenarios may be sourced from
    # different Steel-iq run years) - merged in below on (region, year) so each mode is anchored
    # to its own year's Worldsteel production.
    qmax_frames = []
    for y in years:
        qmax_y = _prepare_worldsteel_qmax(
            worldsteel,
            category=category,
            year=y,
            qmax_multiplier=qmax_multiplier,
            qmax_source=qmax_source,
            region_col=ws_region_col,
        )
        qmax_y["year"] = y
        qmax_frames.append(qmax_y)
    qmax = pd.concat(qmax_frames, ignore_index=True)

    merged = price_ladder.merge(
        qmax[
            [ws_region_col, "year", "q_max_Mt", "q_max_base_Mt", "q_max_multiplier", "q_max_source"]
        ],
        left_on=[region_col, "year"],
        right_on=[ws_region_col, "year"],
        how="inner",
    )
    if merged.empty:
        raise ValueError(
            f"No overlapping values between Steel-iq ladder (using {region_col}) and Worldsteel "
            f"q_max (using {ws_region_col})."
        )

    point_frames: list[pd.DataFrame] = []
    param_frames: list[pd.DataFrame] = []

    for (mode, region), region_df in merged.groupby(["mode", region_col], dropna=False):
        supply_q = region_df["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)
        if float(np.nanmax(supply_q)) <= float(np.nanmin(supply_q)):
            # A (mode, region) with only one distinct price point (e.g. a single furnace group)
            # has zero supply span and can't be stretched to the Worldsteel q_max - skip it rather
            # than crash the whole region_type/route_group run.
            print(
                f"[WARN] Skipping mode={mode} region={region}: only a single Steel-iq price point "
                f"(n={len(region_df)} rows), cannot fit/stretch a supply curve."
            )
            continue

        q_max_val = float(region_df["q_max_Mt"].iloc[0])
        q_max_base_val = float(region_df["q_max_base_Mt"].iloc[0])
        q_max_multiplier_val = float(region_df["q_max_multiplier"].iloc[0])
        q_max_source_val = str(region_df["q_max_source"].iloc[0])
        year_val = int(region_df["year"].iloc[0])
        points, params = _build_region_curves(
            region_df,
            q_max_Mt=q_max_val,
            q_max_base_Mt=q_max_base_val,
            q_max_multiplier=q_max_multiplier_val,
            q_max_source=q_max_source_val,
            year=year_val,
            category=category,
            route_group=route_group,
            region_col=region_col,
            mode=str(mode),
        )
        point_frames.append(points)
        param_frames.append(params)

    if not point_frames:
        raise ValueError(
            f"No regions with a usable (multi-point) Steel-iq supply curve for "
            f"region_type={region_type}, route_group={route_group}."
        )

    points_out = (
        pd.concat(point_frames, ignore_index=True)
        .sort_values(["mode", region_col, "fit_model", "price_rank"])
        .reset_index(drop=True)
    )
    params_out = (
        pd.concat(param_frames, ignore_index=True)
        .sort_values(["mode", region_col, "fit_model"])
        .reset_index(drop=True)
    )

    points_output = Path(points_output)
    points_output.parent.mkdir(parents=True, exist_ok=True)
    points_out.to_parquet(points_output, index=False)

    params_output = Path(params_output)
    params_output.parent.mkdir(parents=True, exist_ok=True)
    params_out.to_parquet(params_output, index=False)

    return points_out, params_out


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Fit Steel-iq price-capacity curves first, then stretch to Worldsteel production. "
            "Uses Approach B: loads config directly."
        )
    )
    parser.add_argument(
        "steel_iq_input", type=Path, help="Path to merged Steel-iq CSV file (A_11a output)"
    )
    parser.add_argument("worldsteel_input", type=Path, help="Path to WorldSteel parquet file")
    parser.add_argument("points_output", type=Path, help="Path to output points parquet")
    parser.add_argument("params_output", type=Path, help="Path to output params parquet")
    parser.add_argument(
        "--region-type",
        type=str,
        required=True,
        choices=["REMIND", "ATLAS"],
        help="Region type for processing",
    )
    parser.add_argument(
        "--route-group",
        type=str,
        required=True,
        choices=sorted(STEEL_IQ_CONFIG.get("route_groups", {})),
        help="Which route_group this Steel-iq input was built from (carried through as metadata)",
    )
    args = parser.parse_args()

    points, params = process_worldsteel_anchored_curves(
        steel_iq_input=args.steel_iq_input,
        worldsteel_input=args.worldsteel_input,
        points_output=args.points_output,
        params_output=args.params_output,
        region_type=args.region_type,
        route_group=args.route_group,
    )

    print(f"Wrote {len(points):,} rows to {args.points_output}")
    print(f"Wrote {len(params):,} rows to {args.params_output}")


if __name__ == "__main__":
    main()
