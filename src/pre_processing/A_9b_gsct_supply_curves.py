"""Build REMIND/ATLAS grey steel supply curves from GSCT prices and capacities,
then stretch to Worldsteel production.

For each region and each GSCT model year (config.yaml's gsct.years), this script:
1) Uses that year's GSCT prices as the price ladder (ascending) and GSCT cumulative nominal
   capacity as quantity.
2) Fits linear, exponential, and sigma curves (OLS) to GSCT points.
3) Maps every GSCT price to an implied quantity on each fitted curve.
4) Stretches implied quantities from the GSCT maximum to Worldsteel q_max (independent of GSCT
   year -- the same anchor is reused for every year of a region).

Outputs are mirrored to the sibling ATLAS-Trade repository.

This is Stage A_9b of the ATLAS-Trade data pipeline.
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

# Load config directly (Approach B)
CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)


def _canonical_category(value: object) -> str:
    text = "" if pd.isna(value) else str(value)
    norm = "".join(ch.lower() for ch in text if ch.isalnum())
    match = re.fullmatch(r"p0*([0-9]+)(.*)", norm)
    if not match:
        return norm
    number = int(match.group(1))
    tail = match.group(2)
    return f"p{number:02d}{tail}"


def _prepare_gsct_prices(
    gsct: pd.DataFrame, region_col: str, year_col: str = "model_year"
) -> pd.DataFrame:
    """Prepare GSCT price ladder with cumulative capacity by region and model year."""
    required = {region_col, year_col, "total_cost_eur_per_t", "nominal_capacity_kt_y"}
    missing = required.difference(gsct.columns)
    if missing:
        raise KeyError(f"Missing columns in GSCT input: {sorted(missing)}")

    data = gsct.copy()
    data["nominal_capacity_kt_y"] = pd.to_numeric(data["nominal_capacity_kt_y"], errors="coerce")
    data["total_cost_eur_per_t"] = pd.to_numeric(data["total_cost_eur_per_t"], errors="coerce")
    data = data.dropna(
        subset=[region_col, year_col, "total_cost_eur_per_t", "nominal_capacity_kt_y"]
    )

    ladder = (
        data.groupby([region_col, year_col, "total_cost_eur_per_t"], as_index=False)
        .agg(nominal_capacity_kt_y=("nominal_capacity_kt_y", "sum"))
        .sort_values([region_col, year_col, "total_cost_eur_per_t"])
        .reset_index(drop=True)
    )

    ladder["capacity_Mt_y"] = ladder["nominal_capacity_kt_y"] / 1000.0
    ladder["gsct_cumulative_supply_Mt"] = ladder.groupby([region_col, year_col])[
        "capacity_Mt_y"
    ].cumsum()
    ladder["price_rank"] = ladder.groupby([region_col, year_col]).cumcount() + 1
    return ladder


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

        qmax = (
            subset.groupby(region_col, as_index=False)
            .agg(worldsteel_quantity_kt=("quantity", "sum"))
            .rename(columns={region_col: region_col})
        )
        qmax["q_max_source"] = f"production_{year}"
    elif qmax_source == "production_max":
        subset = data[data["category_key"] == wanted].copy()
        if subset.empty:
            raise ValueError(f"No Worldsteel rows found for category={category}.")

        qmax = (
            subset.groupby(region_col, as_index=False)
            .agg(worldsteel_quantity_kt=("quantity", "max"))
            .rename(columns={region_col: region_col})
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
    q_pre: np.ndarray, q_min: float, q_gsct_max: float, q_worldsteel_max: float
) -> np.ndarray:
    span_gsct = q_gsct_max - q_min
    span_worldsteel = q_worldsteel_max - q_min
    if not np.isfinite(span_gsct) or span_gsct <= 1e-12:
        return np.full_like(q_pre, np.nan, dtype=float)
    scale = span_worldsteel / span_gsct
    return q_min + (q_pre - q_min) * scale


def _solve_sigma_params(
    prices: np.ndarray, gsct_q: np.ndarray, q_min: float, q_gsct_max: float
) -> tuple[float, float, float]:
    p_min = float(np.nanmin(prices))
    p_max = float(np.nanmax(prices))

    span = max(q_gsct_max - q_min, 1e-6)
    k0 = 6.0 / span
    m0 = 0.5 * (q_min + q_gsct_max)

    def objective(theta: np.ndarray) -> float:
        log_k, m = float(theta[0]), float(theta[1])
        k = float(np.exp(log_k))
        q_hat = _sigma_inverse_price_to_q(prices, p_min, p_max, q_min, q_gsct_max, k, m)
        valid = np.isfinite(q_hat) & np.isfinite(gsct_q)
        if valid.sum() == 0:
            return 1e20
        err = q_hat[valid] - gsct_q[valid]
        return float(np.mean(err**2))

    bounds = [
        (np.log(1e-6), np.log(1e3)),
        (q_min - 0.5 * span, q_gsct_max + 0.5 * span),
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
    region_col: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build supply curves for a single region."""
    region = str(region_df[region_col].iloc[0])
    region_df = region_df.sort_values("total_cost_eur_per_t").copy()

    prices = region_df["total_cost_eur_per_t"].to_numpy(dtype=float)
    gsct_q = region_df["gsct_cumulative_supply_Mt"].to_numpy(dtype=float)

    p_min = float(prices[0])
    p_max = float(prices[-1])
    q_min = float(gsct_q[0])
    q_gsct_max = float(gsct_q[-1])
    q_max = float(q_max_Mt)

    if not np.isfinite(q_max) or q_max <= q_min:
        raise ValueError(
            f"Region {region}: worldsteel q_max_Mt={q_max:.6g} must be greater than q_min_Mt={q_min:.6g}."
        )

    if q_gsct_max <= q_min:
        raise ValueError(
            f"Region {region}: GSCT q_max_Mt={q_gsct_max:.6g} must be greater than q_min_Mt={q_min:.6g}."
        )

    stretch_factor = (q_max - q_min) / (q_gsct_max - q_min)

    rows: list[dict[str, float | int | str]] = []
    params: list[dict[str, float | int | str]] = []

    # Linear OLS on GSCT points, then stretch quantity axis to Worldsteel q_max.
    if len(gsct_q) >= 2:
        slope, intercept = np.polyfit(gsct_q, prices, 1)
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
    q_linear = _stretch_quantity(q_linear_pre, q_min, q_gsct_max, q_max)

    for rank, price, q in zip(region_df["price_rank"], prices, q_linear):
        rows.append(
            {
                region_col: region,
                "year": int(year),
                "category": category,
                "fit_model": "linear",
                "price_rank": int(rank),
                "total_cost_eur_per_t": float(price),
                "implied_supply_Mt": float(q),
                "implied_supply_kt_y": float(q) * 1000.0,
                "gsct_cumulative_supply_Mt": float(
                    region_df.loc[
                        region_df["price_rank"] == rank, "gsct_cumulative_supply_Mt"
                    ].iloc[0]
                ),
                "q_min_anchor_Mt": q_min,
                "q_max_anchor_Mt": q_max,
                "q_gsct_max_Mt": q_gsct_max,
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
            region_col: region,
            "year": int(year),
            "category": category,
            "fit_model": "linear",
            "n_price_points": int(len(prices)),
            "q_min_anchor_Mt": q_min,
            "q_max_anchor_Mt": q_max,
            "q_gsct_max_Mt": q_gsct_max,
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

    # Exponential OLS on GSCT points via log(price) = alpha + beta * q.
    valid_exp_fit = np.isfinite(gsct_q) & np.isfinite(prices) & (prices > 0)
    if valid_exp_fit.sum() >= 2:
        exp_rate, exp_log_scale = np.polyfit(
            gsct_q[valid_exp_fit], np.log(prices[valid_exp_fit]), 1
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
    q_exp = _stretch_quantity(q_exp_pre, q_min, q_gsct_max, q_max)

    for rank, price, q in zip(region_df["price_rank"], prices, q_exp):
        rows.append(
            {
                region_col: region,
                "year": int(year),
                "category": category,
                "fit_model": "exp",
                "price_rank": int(rank),
                "total_cost_eur_per_t": float(price),
                "implied_supply_Mt": float(q),
                "implied_supply_kt_y": float(q) * 1000.0,
                "gsct_cumulative_supply_Mt": float(
                    region_df.loc[
                        region_df["price_rank"] == rank, "gsct_cumulative_supply_Mt"
                    ].iloc[0]
                ),
                "q_min_anchor_Mt": q_min,
                "q_max_anchor_Mt": q_max,
                "q_gsct_max_Mt": q_gsct_max,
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
            region_col: region,
            "year": int(year),
            "category": category,
            "fit_model": "exp",
            "n_price_points": int(len(prices)),
            "q_min_anchor_Mt": q_min,
            "q_max_anchor_Mt": q_max,
            "q_gsct_max_Mt": q_gsct_max,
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

    # Sigma OLS on GSCT points, then stretch quantity axis to Worldsteel q_max.
    k, m, sigma_obj = _solve_sigma_params(prices, gsct_q, q_min, q_gsct_max)
    q_sigma_pre = _sigma_inverse_price_to_q(prices, p_min, p_max, q_min, q_gsct_max, k, m)
    q_sigma = _stretch_quantity(q_sigma_pre, q_min, q_gsct_max, q_max)

    for rank, price, q in zip(region_df["price_rank"], prices, q_sigma):
        rows.append(
            {
                region_col: region,
                "year": int(year),
                "category": category,
                "fit_model": "sigma",
                "price_rank": int(rank),
                "total_cost_eur_per_t": float(price),
                "implied_supply_Mt": float(q),
                "implied_supply_kt_y": float(q) * 1000.0,
                "gsct_cumulative_supply_Mt": float(
                    region_df.loc[
                        region_df["price_rank"] == rank, "gsct_cumulative_supply_Mt"
                    ].iloc[0]
                ),
                "q_min_anchor_Mt": q_min,
                "q_max_anchor_Mt": q_max,
                "q_gsct_max_Mt": q_gsct_max,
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
            region_col: region,
            "year": int(year),
            "category": category,
            "fit_model": "sigma",
            "n_price_points": int(len(prices)),
            "q_min_anchor_Mt": q_min,
            "q_max_anchor_Mt": q_max,
            "q_gsct_max_Mt": q_gsct_max,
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


def _fill_missing_regions(
    params_in: pd.DataFrame,
    worldsteel: pd.DataFrame,
    category: str,
    qmax_multiplier: float,
    qmax_source: str,
    region_col: str,
) -> pd.DataFrame:
    """Fill missing regions (MEA, SSA, CAZ) with scaled parameters from reference regions,
    independently for every year present in params_in."""
    params = params_in.copy()
    existing_regions = set(params[region_col].unique())

    # Define missing regions and their reference regions
    missing_configs = {
        "MEA": {"ref_region": "EUR", "exp_scale_multiplier": 0.8},
        "SSA": {"ref_region": "EUR", "exp_scale_multiplier": 1.1},
        "CAZ": {"ref_region": "USA", "exp_scale_multiplier": 1.0},  # Direct copy
    }

    # Get Worldsteel qmax data for all regions
    required_ws = {"Year", region_col, "category", "quantity"}
    missing = required_ws.difference(worldsteel.columns)
    if missing:
        raise KeyError(f"Missing columns in Worldsteel input: {sorted(missing)}")

    ws_data = worldsteel.copy()
    ws_data["Year"] = pd.to_numeric(ws_data["Year"], errors="coerce")
    ws_data["quantity"] = pd.to_numeric(ws_data["quantity"], errors="coerce")
    ws_data["category_key"] = ws_data["category"].map(_canonical_category)
    wanted = _canonical_category(category)

    # Process each missing region
    new_rows = []
    for target_region, region_config in missing_configs.items():
        if target_region in existing_regions:
            continue  # Region already exists, skip

        ref_region = region_config["ref_region"]
        exp_scale_multiplier = region_config["exp_scale_multiplier"]

        # Get reference region parameters, for every year they're available
        ref_params = params[(params[region_col] == ref_region) & (params["category"] == category)]

        if ref_params.empty:
            print(f"[WARN] Reference region {ref_region} not found for {target_region}. Skipping.")
            continue

        for year, ref_year_params in ref_params.groupby("year"):
            # Get Worldsteel qmax for target region
            if qmax_source == "production_year":
                subset = ws_data[
                    (ws_data["Year"] == year)
                    & (ws_data["category_key"] == wanted)
                    & (ws_data[region_col] == target_region)
                ]
                if subset.empty:
                    print(
                        f"[WARN] No Worldsteel data for {target_region} in year {year}. Skipping."
                    )
                    continue
                ws_qty_kt = float(subset["quantity"].sum())
                q_max_source_str = f"production_{year}"
            elif qmax_source == "production_max":
                subset = ws_data[
                    (ws_data["category_key"] == wanted) & (ws_data[region_col] == target_region)
                ]
                if subset.empty:
                    print(f"[WARN] No Worldsteel data for {target_region}. Skipping.")
                    continue
                ws_qty_kt = float(subset["quantity"].max())
                q_max_source_str = "production_max"
            else:
                raise ValueError(f"Unsupported qmax_source: {qmax_source}")

            q_max_base_Mt = ws_qty_kt / 1000.0
            q_max_Mt = q_max_base_Mt * qmax_multiplier

            # Create new parameter rows for each fit model, for this year
            for _, ref_row in ref_year_params.iterrows():
                new_row = ref_row.copy()
                new_row[region_col] = target_region

                # Scale exp_scale based on region rules
                if np.isfinite(ref_row["exp_scale"]):
                    new_row["exp_scale"] = float(ref_row["exp_scale"]) * exp_scale_multiplier
                else:
                    new_row["exp_scale"] = np.nan

                # exp_rate copied unchanged from reference
                if np.isfinite(ref_row["exp_rate"]):
                    new_row["exp_rate"] = float(ref_row["exp_rate"])
                else:
                    new_row["exp_rate"] = np.nan

                # Scale linear intercept according to same multiplier
                if (
                    "linear_intercept_eur_per_t" in ref_row.index
                    and pd.notna(ref_row["linear_intercept_eur_per_t"])
                    and np.isfinite(ref_row["linear_intercept_eur_per_t"])
                ):
                    new_row["linear_intercept_eur_per_t"] = (
                        float(ref_row["linear_intercept_eur_per_t"]) * exp_scale_multiplier
                    )
                else:
                    new_row["linear_intercept_eur_per_t"] = np.nan

                # Update qmax values
                new_row["q_max_anchor_Mt"] = q_max_Mt
                new_row["q_max_base_Mt"] = q_max_base_Mt
                new_row["q_max_multiplier"] = float(qmax_multiplier)
                new_row["q_max_source"] = q_max_source_str

                new_rows.append(new_row)

    if new_rows:
        new_params_df = pd.DataFrame(new_rows)
        params = pd.concat([params, new_params_df], ignore_index=True)
        print(f"[OK] Added {len(new_rows)} rows for missing regions")

    return params.sort_values([region_col, "year", "fit_model"]).reset_index(drop=True)


def process_worldsteel_anchored_curves(
    gsct_input: Path,
    worldsteel_input: Path,
    points_output: Path,
    params_output: Path,
    region_type: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Process GSCT supply curves anchored to WorldSteel production."""
    # Load parameters from config
    category = CONFIG["gsct"]["category"]
    qmax_multiplier = CONFIG["gsct"]["qmax_multiplier"]
    qmax_source = CONFIG["gsct"]["qmax_source"]
    configured_years = list(CONFIG["gsct"]["years"])
    # WorldSteel q_max is independent of the GSCT model year under "production_max" (the only
    # source currently configured); this is only a fallback reference year for the unused
    # "production_year" source.
    qmax_reference_year = max(configured_years)

    gsct_input = Path(gsct_input)
    worldsteel_input = Path(worldsteel_input)

    if not gsct_input.exists():
        raise FileNotFoundError(f"GSCT input not found: {gsct_input}")
    if not worldsteel_input.exists():
        raise FileNotFoundError(f"Worldsteel input not found: {worldsteel_input}")

    # Determine region column based on region_type
    region_col = "ATLAS_CODE" if region_type == "ATLAS" else "remind_region"

    gsct = pd.read_csv(gsct_input)
    worldsteel = pd.read_parquet(worldsteel_input)

    # Ensure the region column exists in GSCT data
    if region_col not in gsct.columns:
        available_cols = list(gsct.columns)
        raise KeyError(
            f"Region column '{region_col}' not found in GSCT data. Available: {available_cols}"
        )
    if "model_year" not in gsct.columns:
        raise KeyError("GSCT input is missing a 'model_year' column required for per-year curves.")

    gsct_years = sorted(
        pd.to_numeric(gsct["model_year"], errors="coerce").dropna().unique().astype(int).tolist()
    )
    if gsct_years != sorted(configured_years):
        print(
            f"Warning: GSCT input years {gsct_years} do not match config.yaml gsct.years "
            f"{sorted(configured_years)}."
        )

    price_ladder = _prepare_gsct_prices(gsct, region_col, year_col="model_year")

    # For worldsteel, the region column is always named 'region' (regardless of region_type)
    # but it contains the actual region codes:
    # - For REMIND: contains REMIND region codes (to merge with GSCT's remind_region)
    # - For ATLAS: contains ATLAS_CODE values (to merge with GSCT's ATLAS_CODE)
    ws_region_col = "region"
    if ws_region_col not in worldsteel.columns:
        available_cols = list(worldsteel.columns)
        raise KeyError(
            f"Region column '{ws_region_col}' not found in Worldsteel data. Available: {available_cols}"
        )

    qmax = _prepare_worldsteel_qmax(
        worldsteel,
        category=category,
        year=qmax_reference_year,
        qmax_multiplier=qmax_multiplier,
        qmax_source=qmax_source,
        region_col=ws_region_col,
    )

    # Merge GSCT price ladder with worldsteel qmax
    # Use left_on=region_col (GSCT's region column) and right_on=ws_region_col (worldsteel's region column)
    # This allows merging on the correct region codes without renaming

    merged = price_ladder.merge(
        qmax[[ws_region_col, "q_max_Mt", "q_max_base_Mt", "q_max_multiplier", "q_max_source"]],
        left_on=region_col,
        right_on=ws_region_col,
        how="inner",
    )
    if merged.empty:
        raise ValueError(
            f"No overlapping values between GSCT ladder (using {region_col}) and Worldsteel "
            f"q_max (using {ws_region_col})."
        )

    point_frames: list[pd.DataFrame] = []
    param_frames: list[pd.DataFrame] = []

    for (region, model_year), region_year_df in merged.groupby(
        [region_col, "model_year"], dropna=False
    ):
        q_max_val = float(region_year_df["q_max_Mt"].iloc[0])
        q_max_base_val = float(region_year_df["q_max_base_Mt"].iloc[0])
        q_max_multiplier_val = float(region_year_df["q_max_multiplier"].iloc[0])
        q_max_source_val = str(region_year_df["q_max_source"].iloc[0])
        points, params = _build_region_curves(
            region_year_df,
            q_max_Mt=q_max_val,
            q_max_base_Mt=q_max_base_val,
            q_max_multiplier=q_max_multiplier_val,
            q_max_source=q_max_source_val,
            year=int(model_year),
            category=category,
            region_col=region_col,
        )
        point_frames.append(points)
        param_frames.append(params)

    points_out = (
        pd.concat(point_frames, ignore_index=True)
        .sort_values([region_col, "year", "fit_model", "price_rank"])
        .reset_index(drop=True)
    )
    params_out = (
        pd.concat(param_frames, ignore_index=True)
        .sort_values([region_col, "year", "fit_model"])
        .reset_index(drop=True)
    )

    # Fill missing regions (MEA, SSA, CAZ) with scaled parameters, per year
    # worldsteel has column 'region', but params_out has column 'region_col'
    # Rename worldsteel's region column to match params_out's region column
    worldsteel_for_fill = worldsteel.rename(columns={ws_region_col: region_col})
    params_out = _fill_missing_regions(
        params_out,
        worldsteel_for_fill,
        category=category,
        qmax_multiplier=qmax_multiplier,
        qmax_source=qmax_source,
        region_col=region_col,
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
            "Fit GSCT price-capacity curves first, then stretch to Worldsteel production. "
            "Uses Approach B: loads config directly."
        )
    )
    parser.add_argument("gsct_input", type=Path, help="Path to GSCT CSV file")
    parser.add_argument("worldsteel_input", type=Path, help="Path to WorldSteel parquet file")
    parser.add_argument("points_output", type=Path, help="Path to output points parquet")
    parser.add_argument("params_output", type=Path, help="Path to output params parquet")
    parser.add_argument(
        "params_output_ext", type=Path, help="Path to output params parquet (ATLAS-Trade)"
    )
    parser.add_argument(
        "--region-type",
        type=str,
        required=True,
        choices=["REMIND", "ATLAS"],
        help="Region type for processing",
    )
    args = parser.parse_args()

    points, params = process_worldsteel_anchored_curves(
        gsct_input=args.gsct_input,
        worldsteel_input=args.worldsteel_input,
        points_output=args.points_output,
        params_output=args.params_output,
        region_type=args.region_type,
    )

    if args.params_output_ext != args.params_output:
        args.params_output_ext.parent.mkdir(parents=True, exist_ok=True)
        params.to_parquet(args.params_output_ext, index=False)

    print(f"Wrote {len(points):,} rows to {args.points_output}")
    print(f"Wrote {len(params):,} rows to {args.params_output}")
    print(f"Wrote {len(params):,} rows to {args.params_output_ext}")


if __name__ == "__main__":
    main()
