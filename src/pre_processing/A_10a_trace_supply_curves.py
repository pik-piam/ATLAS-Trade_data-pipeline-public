"""Process TRACE steel/HBI marginal-cost CSV files into tidy, aggregated, and fit parquet tables.

Unified REMIND + ATLAS workflow (parameterized by --region-type), replacing the former separate
A_10a_trace_supply_curves_REMIND.py / _ATLAS.py scripts. Both region types share the same TRACE
export format: <region_code>_marginal_cost_<product>.csv under <input_dir>/{REMIND,ATLAS}/<year>/,
with hbi/steel CSVs holding demand [t], load [t/h], lcox [EUR/t], and product_demand_mt columns.
REMIND's files carry REMIND's 12 H12 region codes directly (CAZ, CHA, EUR, ... incl. NEU); ATLAS's
carry its 27 region codes. Both are already 1:1 with their respective regions, so no many-to-one
aggregation across TRACE sub-regions is needed for either.

REMIND and ATLAS now go through the same fitting logic and produce the same column schema and
product coverage (steel, hbi, combined) for both the aggregated table and the fit summary: x =
supply_Mt, y = LCOX_incl_ore -- cost as a function of supply. This is the orientation ATLAS-Trade's
projection.py (HBI_EXP_SUPPLY_FILE) expects for its market-clearing solver. The two region types
differ only in which region-id column they carry (REMIND_region, 12 H12 codes vs. region_atlas, 27
ATLAS codes) and the underlying fitted numbers -- not in structure.

The fit summary carries six fit_model rows per (region, product, year): the original unconstrained
"ols"/"exp"/"sigma", plus "log_linear", "power", and "sigma_anchored" -- each of the latter three
anchored so the fitted curve passes exactly through that curve's lowest-supply point (see the
"ANCHORED FIT MODEL HELPERS" section below for the y0 + f(x) - f(x0) construction used). r_squared
(alongside rmse/mae) is populated for every fit_model row, including all-NaN fallback rows for
degenerate curves (too few points, non-positive x0, etc.), so it's always present as a quality check.

Expected TRACE filename pattern per file stem: <region_code>_marginal_cost_<product>.csv
Examples: BRA_marginal_cost_hbi.csv (ATLAS), CAZ_marginal_cost_steel.csv (REMIND)

For both region types, hbi and steel are paired on the union of their production_Mt grids to
synthesize a "combined" product (LCOX summed, i.e. LCOX_EUR_p_t/LCOX_incl_ore + ore cost). If one
side is missing a point at a given production_Mt, its LCOX is filled from the nearest available
production_Mt on that side rather than dropping the point (see _merge_hbi_steel_nearest) -- this is
exact, not approximate, for steel: its marginal cost is quantity-independent (flat across the whole
demand range), so the TRACE export emits only a single row for it, and every point on the union grid
correctly gets that same constant value. Standalone "steel" is therefore not a meaningful curve to
fit for either region type -- REMIND builds its standalone hbi/steel rows straight from each
product's own native TRACE grid, so steel's single point falls below the two-observation minimum
and its fit rows come out all-NaN; ATLAS builds all of hbi/steel/combined from the same hbi+steel
union grid, so steel's broadcast-constant LCOX still spans many supply_Mt points and produces a
fit, but a degenerate, uninformative one (zero cost variance -- slope/rate ~0, r_squared
meaningless). Either way, "combined" is the meaningful, non-degenerate curve to use, and both
A_10b plotting scripts exclude "steel" from their FIT_PRODUCTS summary-page set.

This is Stage A_10a of the ATLAS-Trade data pipeline.
Uses Approach B: loads config.yaml directly instead of receiving params from Snakefile.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.optimize import curve_fit
from scipy.stats import linregress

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

# TRACE input directory comes from the central path authority (config/paths.py).
from config import paths as P

TRACE_INPUT_DIR = P.TRACE_INPUT
ORE_COST_EUR_PER_T = float(CONFIG.get("trace", {}).get("ore_cost_EUR_per_t", 97 * 1.59))

FIT_PRODUCTS = ["steel", "hbi", "combined"]  # shared by REMIND and ATLAS fits


# --- SHARED HELPER FUNCTIONS ---


def _norm(text: str) -> str:
    """Normalize text for robust, case-insensitive column matching."""
    return "".join(ch.lower() for ch in text if ch.isalnum())


def _find_column(df: pd.DataFrame, candidates: list[str]) -> str:
    """Find the first matching column from candidate names."""
    normalized = {_norm(col): col for col in df.columns}
    for name in candidates:
        key = _norm(name)
        if key in normalized:
            return normalized[key]
    raise KeyError(f"None of the expected columns found: {candidates}")


def _parse_region_product(file_path: Path) -> tuple[str, str]:
    """Extract region code and product from '<region_code>_marginal_cost_<product>.csv'."""
    stem = file_path.stem
    if "_marginal_cost_" not in stem:
        raise ValueError(
            f"Could not parse region/product from filename '{file_path.name}'. "
            "Expected pattern '<region_code>_marginal_cost_<product>.csv'."
        )
    region, product = stem.split("_marginal_cost_", 1)
    return region, product.lower()


def _collect_year_folders(input_dir: Path, region_type: str) -> list[tuple[int, Path]]:
    """Return sorted list of (year, folder) under input_dir/<region_type>.

    Expected directory structure: input_dir/<region_type>/<year>/<region>_marginal_cost_<product>.csv
    """
    region_dir = Path(input_dir).resolve() / region_type
    if not region_dir.is_dir():
        raise FileNotFoundError(f"{region_type} directory not found: {region_dir}")

    folders: list[tuple[int, Path]] = []
    for folder in sorted(region_dir.glob("*")):
        if not folder.is_dir():
            continue
        try:
            year = int(folder.name)
        except ValueError:
            continue
        folders.append((year, folder))

    if not folders:
        raise FileNotFoundError(
            f"No year folders found under: {region_dir}. Expected directories named like '2050'."
        )

    return folders


def _load_csv(csv_file: Path) -> pd.DataFrame:
    """Read one TRACE marginal-cost CSV. ATLAS and REMIND exports share this schema."""
    # Auto-detect separator because TRACE files can differ across years (e.g. ',' vs ';').
    df = pd.read_csv(csv_file, sep=None, engine="python")

    demand_col = _find_column(df, ["demand [t]", "demand[t]", "demand t"])
    load_col = _find_column(df, ["load [t/h]", "load t/h", "load[t/h]"])
    production_col = _find_column(
        df, ["product_demand_mt", "product demand mt", "product_demand_Mt"]
    )
    lcox_col = _find_column(
        df,
        [
            "lcox [EUR/t]",
            "LCOX [EUR/t]",
            "LCOX[EUR/t]",
            "lcox[EUR/t]",
            "LCOX EUR/t",
            "lcox EUR/t",
        ],
    )

    return pd.DataFrame(
        {
            "demand_t": pd.to_numeric(df[demand_col], errors="coerce"),
            "load_t_p_h": pd.to_numeric(df[load_col], errors="coerce"),
            "production_Mt": pd.to_numeric(df[production_col], errors="coerce"),
            "lcox_EUR_p_t": pd.to_numeric(df[lcox_col], errors="coerce"),
        }
    ).dropna(subset=["production_Mt"])


def _fit_metrics(y_true: pd.Series, y_pred: np.ndarray) -> dict[str, float]:
    """Calculate common fit diagnostics on the original scale."""
    y_arr = pd.to_numeric(y_true, errors="coerce").to_numpy(dtype=float)
    pred_arr = np.asarray(y_pred, dtype=float)
    valid = np.isfinite(y_arr) & np.isfinite(pred_arr)
    if valid.sum() == 0:
        return {"r_squared": float("nan"), "rmse": float("nan"), "mae": float("nan")}

    y_arr = y_arr[valid]
    pred_arr = pred_arr[valid]
    residuals = y_arr - pred_arr
    ss_res = float(np.sum(residuals**2))
    ss_tot = float(np.sum((y_arr - np.mean(y_arr)) ** 2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    rmse = float(np.sqrt(np.mean(residuals**2)))
    mae = float(np.mean(np.abs(residuals)))
    return {"r_squared": r_squared, "rmse": rmse, "mae": mae}


def _sigma_curve(
    x: np.ndarray, lower: float, delta: float, midpoint: float, steepness: float
) -> np.ndarray:
    """Monotonic sigma/logistic curve: y = lower + delta / (1 + exp(-steepness * (x - midpoint)))."""
    x_arr = np.asarray(x, dtype=float)
    return lower + delta / (1.0 + np.exp(-steepness * (x_arr - midpoint)))


def _exp_curve(x: np.ndarray, scale: float, rate: float) -> np.ndarray:
    """Exponential curve: y = scale * exp(rate * x)."""
    x_arr = np.asarray(x, dtype=float)
    return scale * np.exp(rate * x_arr)


def _load_product_csv(csv_file: Path) -> pd.DataFrame:
    """Read one marginal-cost CSV and return (production_Mt, lcox_EUR_p_t) columns."""
    data = _load_csv(csv_file)[["production_Mt", "lcox_EUR_p_t"]]
    return data.drop_duplicates(subset=["production_Mt"]).sort_values("production_Mt")


def _merge_hbi_steel_nearest(
    hbi_df: pd.DataFrame, steel_df: pd.DataFrame
) -> tuple[pd.DataFrame, int, int]:
    """Pair hbi and steel points on the union of their production_Mt grids.

    For a given production_Mt, the exact LCOX is used if that grid has a point there; otherwise the
    nearest available production_Mt on that side's grid is used as a fallback. This is the correct
    (not approximate) way to combine them when one side's marginal cost is quantity-independent: the
    TRACE export then emits a single row for that side (steel's LCOX is typically flat across the
    whole demand range), and nearest-neighbor fill broadcasts that constant onto the other side's
    full grid -- e.g. when the steel file has a sparser demand grid than the hbi file.

    Returns (merged_df, n_hbi_fallback, n_steel_fallback) where the fallback counts are the number of
    union grid points that had to borrow a value from a different production_Mt on that side.
    """
    union_grid = (
        pd.DataFrame(
            {
                "production_Mt": np.union1d(
                    hbi_df["production_Mt"].to_numpy(), steel_df["production_Mt"].to_numpy()
                )
            }
        )
        .sort_values("production_Mt")
        .reset_index(drop=True)
    )

    hbi_filled = pd.merge_asof(
        union_grid, hbi_df[["production_Mt", "hbi_lcox"]], on="production_Mt", direction="nearest"
    )
    steel_filled = pd.merge_asof(
        union_grid,
        steel_df[["production_Mt", "steel_lcox"]],
        on="production_Mt",
        direction="nearest",
    )

    merged = union_grid.copy()
    merged["hbi_lcox"] = hbi_filled["hbi_lcox"]
    merged["steel_lcox"] = steel_filled["steel_lcox"]

    hbi_exact = set(hbi_df["production_Mt"])
    steel_exact = set(steel_df["production_Mt"])
    n_hbi_fallback = int((~union_grid["production_Mt"].isin(hbi_exact)).sum())
    n_steel_fallback = int((~union_grid["production_Mt"].isin(steel_exact)).sum())

    return merged, n_hbi_fallback, n_steel_fallback


# =============================================================
# SHARED FIT MODEL HELPERS (x = supply_Mt, y = LCOX_incl_ore -- cost as a function of supply)
# Used by both REMIND and ATLAS.
# =============================================================


def _fit_ols_model(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Fit a linear model y = slope * x + intercept."""
    if len(x) < 2:
        return {
            "curve_slope_EUR_p_t_per_Mt": float("nan"),
            "curve_intercept_EUR_p_t": float("nan"),
            "n_observations": int(len(x)),
            "min_supply_Mt": float(np.nanmin(x)) if len(x) else float("nan"),
            "max_supply_Mt": float(np.nanmax(x)) if len(x) else float("nan"),
            "min_cost_EUR_p_t": float(np.nanmin(y)) if len(y) else float("nan"),
            "max_cost_EUR_p_t": float(np.nanmax(y)) if len(y) else float("nan"),
            "r_squared": float("nan"),
            "rmse": float("nan"),
            "mae": float("nan"),
        }

    fit = linregress(x, y)
    y_pred = fit.slope * x + fit.intercept
    metrics = _fit_metrics(pd.Series(y), y_pred)
    return {
        "curve_slope_EUR_p_t_per_Mt": float(fit.slope),
        "curve_intercept_EUR_p_t": float(fit.intercept),
        "n_observations": int(len(x)),
        "min_supply_Mt": float(np.nanmin(x)),
        "max_supply_Mt": float(np.nanmax(x)),
        "min_cost_EUR_p_t": float(np.nanmin(y)),
        "max_cost_EUR_p_t": float(np.nanmax(y)),
        **metrics,
    }


def _fit_exponential_model(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Fit y = a * exp(bx) using non-linear least squares."""
    n_obs = int(len(x))
    if n_obs < 2:
        return {
            "exp_scale": float("nan"),
            "exp_rate": float("nan"),
            "n_observations": n_obs,
            "min_supply_Mt": float(np.nanmin(x)) if n_obs else float("nan"),
            "max_supply_Mt": float(np.nanmax(x)) if n_obs else float("nan"),
            "min_cost_EUR_p_t": float(np.nanmin(y)) if n_obs else float("nan"),
            "max_cost_EUR_p_t": float(np.nanmax(y)) if n_obs else float("nan"),
            "r_squared": float("nan"),
            "rmse": float("nan"),
            "mae": float("nan"),
        }

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)

    positive = y > 0
    if positive.sum() < 2:
        return {
            "exp_scale": float("nan"),
            "exp_rate": float("nan"),
            "n_observations": n_obs,
            "min_supply_Mt": float(np.nanmin(x)),
            "max_supply_Mt": float(np.nanmax(x)),
            "min_cost_EUR_p_t": float(np.nanmin(y)),
            "max_cost_EUR_p_t": float(np.nanmax(y)),
            "r_squared": float("nan"),
            "rmse": float("nan"),
            "mae": float("nan"),
        }

    # Stable starting values from log-linear approximation.
    log_fit = linregress(x[positive], np.log(y[positive]))
    init_scale = float(np.exp(log_fit.intercept))
    init_rate = float(log_fit.slope)

    try:
        params, _ = curve_fit(
            _exp_curve,
            x,
            y,
            p0=[max(init_scale, 1e-9), init_rate],
            bounds=([0.0, -np.inf], [np.inf, np.inf]),
            maxfev=50_000,
        )
        scale, rate = float(params[0]), float(params[1])
        y_pred = _exp_curve(x, scale, rate)
        metrics = _fit_metrics(pd.Series(y), y_pred)
        return {
            "exp_scale": scale,
            "exp_rate": rate,
            "n_observations": n_obs,
            "min_supply_Mt": float(np.nanmin(x)),
            "max_supply_Mt": float(np.nanmax(x)),
            "min_cost_EUR_p_t": float(np.nanmin(y)),
            "max_cost_EUR_p_t": float(np.nanmax(y)),
            **metrics,
        }
    except Exception:
        return {
            "exp_scale": float("nan"),
            "exp_rate": float("nan"),
            "n_observations": n_obs,
            "min_supply_Mt": float(np.nanmin(x)),
            "max_supply_Mt": float(np.nanmax(x)),
            "min_cost_EUR_p_t": float(np.nanmin(y)),
            "max_cost_EUR_p_t": float(np.nanmax(y)),
            "r_squared": float("nan"),
            "rmse": float("nan"),
            "mae": float("nan"),
        }


def _fit_sigma_model(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Fit a monotonic sigmoid curve using non-linear least squares."""
    if len(x) < 4:
        return {
            "sigma_lower": float("nan"),
            "sigma_delta": float("nan"),
            "sigma_midpoint_Mt": float("nan"),
            "sigma_steepness": float("nan"),
            "n_observations": int(len(x)),
            "min_supply_Mt": float(np.nanmin(x)) if len(x) else float("nan"),
            "max_supply_Mt": float(np.nanmax(x)) if len(x) else float("nan"),
            "min_cost_EUR_p_t": float(np.nanmin(y)) if len(y) else float("nan"),
            "max_cost_EUR_p_t": float(np.nanmax(y)) if len(y) else float("nan"),
            "r_squared": float("nan"),
            "rmse": float("nan"),
            "mae": float("nan"),
        }

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    lower0 = float(np.nanmin(y))
    delta0 = float(max(np.nanmax(y) - lower0, 1e-6))
    midpoint0 = float(np.nanmedian(x))
    steepness0 = float(1.0 / max(np.nanstd(x), 1e-6))

    lower_bounds = [0.0, 0.0, float(np.nanmin(x)), 1e-6]
    upper_bounds = [np.inf, np.inf, float(np.nanmax(x)), np.inf]

    try:
        params, _ = curve_fit(
            _sigma_curve,
            x,
            y,
            p0=[lower0, delta0, midpoint0, steepness0],
            bounds=(lower_bounds, upper_bounds),
            maxfev=50_000,
        )
        lower, delta, midpoint, steepness = [float(v) for v in params]
        y_pred = _sigma_curve(x, lower, delta, midpoint, steepness)
        metrics = _fit_metrics(pd.Series(y), y_pred)
        return {
            "sigma_lower": lower,
            "sigma_delta": delta,
            "sigma_midpoint_Mt": midpoint,
            "sigma_steepness": steepness,
            "n_observations": int(len(x)),
            "min_supply_Mt": float(np.nanmin(x)),
            "max_supply_Mt": float(np.nanmax(x)),
            "min_cost_EUR_p_t": float(np.nanmin(y)),
            "max_cost_EUR_p_t": float(np.nanmax(y)),
            **metrics,
        }
    except Exception:
        return {
            "sigma_lower": float("nan"),
            "sigma_delta": float("nan"),
            "sigma_midpoint_Mt": float("nan"),
            "sigma_steepness": float("nan"),
            "n_observations": int(len(x)),
            "min_supply_Mt": float(np.nanmin(x)) if len(x) else float("nan"),
            "max_supply_Mt": float(np.nanmax(x)) if len(x) else float("nan"),
            "min_cost_EUR_p_t": float(np.nanmin(y)) if len(y) else float("nan"),
            "max_cost_EUR_p_t": float(np.nanmax(y)) if len(y) else float("nan"),
            "r_squared": float("nan"),
            "rmse": float("nan"),
            "mae": float("nan"),
        }


# =============================================================
# ANCHORED FIT MODEL HELPERS -- each guarantees y(x[0]) == y[0] exactly by construction:
# for any shape function f(x; params), y(x) = y[0] + f(x; params) - f(x[0]; params) passes through
# the first (lowest-supply) point regardless of the fitted parameter values. x is assumed sorted
# ascending, as it already is by the time these are called from _fit_trace_curves.
# =============================================================


def _fit_log_linear_model(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Fit y = y0 + a*ln(x/x0) + b*(x-x0), anchored through the first point (x0, y0)."""
    n_obs = int(len(x))
    fallback = {
        "loglin_a_EUR_p_t": float("nan"),
        "loglin_b_EUR_p_t_per_Mt": float("nan"),
        "n_observations": n_obs,
        "min_supply_Mt": float(np.nanmin(x)) if n_obs else float("nan"),
        "max_supply_Mt": float(np.nanmax(x)) if n_obs else float("nan"),
        "min_cost_EUR_p_t": float(np.nanmin(y)) if n_obs else float("nan"),
        "max_cost_EUR_p_t": float(np.nanmax(y)) if n_obs else float("nan"),
        "r_squared": float("nan"),
        "rmse": float("nan"),
        "mae": float("nan"),
    }
    # 2 free parameters (a, b); the anchor point contributes no residual, so >=3 points are needed.
    if n_obs < 3:
        return fallback

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    x0, y0 = float(x[0]), float(y[0])
    if x0 <= 0:
        return fallback

    dx = x - x0
    log_ratio = np.log(x / x0)
    design = np.column_stack([log_ratio, dx])
    try:
        coef, *_ = np.linalg.lstsq(design, y - y0, rcond=None)
    except Exception:
        return fallback

    a, b = float(coef[0]), float(coef[1])
    y_pred = y0 + a * log_ratio + b * dx
    metrics = _fit_metrics(pd.Series(y), y_pred)
    return {
        "loglin_a_EUR_p_t": a,
        "loglin_b_EUR_p_t_per_Mt": b,
        "n_observations": n_obs,
        "min_supply_Mt": float(np.nanmin(x)),
        "max_supply_Mt": float(np.nanmax(x)),
        "min_cost_EUR_p_t": float(np.nanmin(y)),
        "max_cost_EUR_p_t": float(np.nanmax(y)),
        **metrics,
    }


def _fit_power_model(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Fit y = y0 + a*(x^p - x0^p), anchored through (x0, y0), p fit freely (generalized root/power)."""
    n_obs = int(len(x))
    fallback = {
        "power_a": float("nan"),
        "power_exponent_p": float("nan"),
        "n_observations": n_obs,
        "min_supply_Mt": float(np.nanmin(x)) if n_obs else float("nan"),
        "max_supply_Mt": float(np.nanmax(x)) if n_obs else float("nan"),
        "min_cost_EUR_p_t": float(np.nanmin(y)) if n_obs else float("nan"),
        "max_cost_EUR_p_t": float(np.nanmax(y)) if n_obs else float("nan"),
        "r_squared": float("nan"),
        "rmse": float("nan"),
        "mae": float("nan"),
    }
    # 2 free parameters (a, p); the anchor point contributes no residual, so >=3 points are needed.
    if n_obs < 3:
        return fallback

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    x0, y0 = float(x[0]), float(y[0])
    if x0 <= 0:
        return fallback

    def model(x: np.ndarray, a: float, p: float) -> np.ndarray:
        return y0 + a * (np.power(x, p) - np.power(x0, p))

    try:
        params, _ = curve_fit(model, x, y, p0=[1.0, 0.5], maxfev=50_000)
        a, p = float(params[0]), float(params[1])
        y_pred = model(x, a, p)
        metrics = _fit_metrics(pd.Series(y), y_pred)
        return {
            "power_a": a,
            "power_exponent_p": p,
            "n_observations": n_obs,
            "min_supply_Mt": float(np.nanmin(x)),
            "max_supply_Mt": float(np.nanmax(x)),
            "min_cost_EUR_p_t": float(np.nanmin(y)),
            "max_cost_EUR_p_t": float(np.nanmax(y)),
            **metrics,
        }
    except Exception:
        return fallback


def _fit_sigma_model_anchored(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Fit an anchored logistic curve: y = y0 + delta*(sig(x) - sig(x0)), sig(x) = 1/(1+exp(-k*(x-m))).

    Unlike `_fit_sigma_model`, this passes through (x0, y0) exactly by construction rather than
    incidentally -- there is no free "lower" parameter, since it's implied by y0/delta/k/m together.
    """
    n_obs = int(len(x))
    fallback = {
        "sigma_anchored_delta_EUR_p_t": float("nan"),
        "sigma_anchored_steepness": float("nan"),
        "sigma_anchored_midpoint_Mt": float("nan"),
        "n_observations": n_obs,
        "min_supply_Mt": float(np.nanmin(x)) if n_obs else float("nan"),
        "max_supply_Mt": float(np.nanmax(x)) if n_obs else float("nan"),
        "min_cost_EUR_p_t": float(np.nanmin(y)) if n_obs else float("nan"),
        "max_cost_EUR_p_t": float(np.nanmax(y)) if n_obs else float("nan"),
        "r_squared": float("nan"),
        "rmse": float("nan"),
        "mae": float("nan"),
    }
    # 3 free parameters (delta, k, m); the anchor point contributes no residual, so >=4 points needed.
    if n_obs < 4:
        return fallback

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    x0, y0 = float(x[0]), float(y[0])

    def sig(x: np.ndarray, k: float, m: float) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-k * (x - m)))

    def model(x: np.ndarray, delta: float, k: float, m: float) -> np.ndarray:
        return y0 + delta * (sig(x, k, m) - sig(np.asarray(x0), k, m))

    span0 = float(max(np.ptp(y), 1e-6))
    midpoint0 = float(np.nanmedian(x))
    steepness0 = float(1.0 / max(np.nanstd(x), 1e-6))

    try:
        params, _ = curve_fit(
            model,
            x,
            y,
            p0=[span0, steepness0, midpoint0],
            bounds=([0.0, 1e-8, -np.inf], [np.inf, np.inf, np.inf]),
            maxfev=50_000,
        )
        delta, steepness, midpoint = [float(v) for v in params]
        y_pred = model(x, delta, steepness, midpoint)
        metrics = _fit_metrics(pd.Series(y), y_pred)
        return {
            "sigma_anchored_delta_EUR_p_t": delta,
            "sigma_anchored_steepness": steepness,
            "sigma_anchored_midpoint_Mt": midpoint,
            "n_observations": n_obs,
            "min_supply_Mt": float(np.nanmin(x)),
            "max_supply_Mt": float(np.nanmax(x)),
            "min_cost_EUR_p_t": float(np.nanmin(y)),
            "max_cost_EUR_p_t": float(np.nanmax(y)),
            **metrics,
        }
    except Exception:
        return fallback


# Model-specific columns per fit_model, plus the shared metrics columns (n_observations,
# min/max_supply_Mt, min/max_cost_EUR_p_t, r_squared, rmse, mae) that every model helper returns.
# "ols"/"exp"/"sigma" are the original unconstrained fits; "log_linear"/"power"/"sigma_anchored" are
# anchored so they pass exactly through each curve's lowest-supply point (see the "ANCHORED FIT MODEL
# HELPERS" section above).
FIT_MODEL_FUNCS: dict[str, Callable[[np.ndarray, np.ndarray], dict[str, float]]] = {
    "ols": _fit_ols_model,
    "exp": _fit_exponential_model,
    "sigma": _fit_sigma_model,
    "log_linear": _fit_log_linear_model,
    "power": _fit_power_model,
    "sigma_anchored": _fit_sigma_model_anchored,
}

FIT_MODEL_SPECIFIC_COLUMNS: dict[str, list[str]] = {
    "ols": ["curve_slope_EUR_p_t_per_Mt", "curve_intercept_EUR_p_t"],
    "exp": ["exp_scale", "exp_rate"],
    "sigma": ["sigma_lower", "sigma_delta", "sigma_midpoint_Mt", "sigma_steepness"],
    "log_linear": ["loglin_a_EUR_p_t", "loglin_b_EUR_p_t_per_Mt"],
    "power": ["power_a", "power_exponent_p"],
    "sigma_anchored": [
        "sigma_anchored_delta_EUR_p_t",
        "sigma_anchored_steepness",
        "sigma_anchored_midpoint_Mt",
    ],
}
_ALL_MODEL_SPECIFIC_COLUMNS = [col for cols in FIT_MODEL_SPECIFIC_COLUMNS.values() for col in cols]


def _fit_trace_curves(data: pd.DataFrame, region_col: str, x_col: str, y_col: str) -> pd.DataFrame:
    """Fit every model in FIT_MODEL_FUNCS (x=<x_col>, y=<y_col>) for steel/hbi/combined products.

    Shared by both REMIND and ATLAS -- the only per-region-type difference is which column carries
    the region id (REMIND_region vs region_atlas); x_col/y_col are supply_Mt/LCOX_incl_ore for both.
    Each (region, product, year) group produces one row per fit_model, all sharing the same column
    schema (model-specific columns are NaN outside their own row) so the output stays tidy/long.
    """
    required = {region_col, "product", "year", x_col, y_col}
    missing = required.difference(data.columns)
    if missing:
        raise KeyError(f"Missing columns in TRACE data: {sorted(missing)}")

    data = data.copy()
    data["product"] = data["product"].astype(str).str.lower()
    data = data[data["product"].isin(FIT_PRODUCTS)].copy()
    data = data.dropna(subset=[x_col, y_col, region_col, "product", "year"])

    fit_rows: list[dict[str, float | str | int]] = []
    for (region, product, year), group in data.groupby(
        [region_col, "product", "year"], dropna=False
    ):
        group = group.sort_values(x_col)
        x = pd.to_numeric(group[x_col], errors="coerce").to_numpy(dtype=float)
        y = pd.to_numeric(group[y_col], errors="coerce").to_numpy(dtype=float)
        valid = np.isfinite(x) & np.isfinite(y)
        x = x[valid]
        y = y[valid]

        if len(x) == 0:
            continue

        # The anchor point the "_anchored"/log-linear models are forced through, i.e. (x[0], y[0])
        # after sorting by x_col -- kept distinct from min_cost_EUR_p_t (== np.nanmin(y)) since the
        # two only coincide when the curve is perfectly monotonic; anchor_cost_EUR_p_t is the actual
        # value used by the anchored fits regardless of monotonicity.
        anchor_cost_EUR_p_t = float(y[0])

        for model_name, fit_fn in FIT_MODEL_FUNCS.items():
            result = fit_fn(x, y)
            fit_rows.append(
                {
                    region_col: region,
                    "product": product,
                    "year": int(year),
                    "fit_model": model_name,
                    "anchor_cost_EUR_p_t": anchor_cost_EUR_p_t,
                    **{col: float("nan") for col in _ALL_MODEL_SPECIFIC_COLUMNS},
                    **result,
                }
            )

    fit_summary = pd.DataFrame(fit_rows)
    fit_summary["fit_model"] = pd.Categorical(
        fit_summary["fit_model"],
        categories=list(FIT_MODEL_FUNCS.keys()),
        ordered=True,
    )
    fit_summary = fit_summary.sort_values([region_col, "product", "year", "fit_model"]).reset_index(
        drop=True
    )
    fit_summary["fit_model"] = fit_summary["fit_model"].astype(str)

    return fit_summary


# =============================================================
# SELECTED FIT: per-curve choice among {log_linear, sigma_anchored, sigma} by R^2, for downstream
# consumers (ATLAS-Trade) that want a single ready-to-evaluate curve rather than all six fit rows.
# =============================================================

# Candidates considered for auto-selection, in tie-break preference order (used only when two
# candidates' r_squared are exactly equal): log_linear first, then sigma_anchored, then sigma.
CANDIDATE_FIT_MODELS_FOR_SELECTION = ["log_linear", "sigma_anchored", "sigma"]

# Same exclusion A_10b's own FIT_PRODUCTS already applies when overlaying fits: "steel" is a
# degenerate, uninformative curve (quantity-independent marginal cost -- see module docstring), so
# it's excluded here too rather than handing ATLAS-Trade a spuriously well-fit flat line.
SELECTABLE_PRODUCTS = ["hbi", "combined"]


def _format_fit_equation(row: pd.Series) -> str:
    """Render the selected model's fitted equation as a human-readable, numbers-plugged-in string."""
    model = row["fit_model"]
    x0 = float(row["min_supply_Mt"])
    y0 = float(row["anchor_cost_EUR_p_t"])

    if model == "log_linear":
        a = float(row["loglin_a_EUR_p_t"])
        b = float(row["loglin_b_EUR_p_t_per_Mt"])
        return (
            f"LCOX(supply) = {y0:.4f} + {a:.6f} * ln(supply / {x0:.4f}) "
            f"+ {b:.6f} * (supply - {x0:.4f})"
        )
    if model == "sigma_anchored":
        delta = float(row["sigma_anchored_delta_EUR_p_t"])
        k = float(row["sigma_anchored_steepness"])
        m = float(row["sigma_anchored_midpoint_Mt"])
        sig = "1 / (1 + exp(-{k:.6f} * ({{x}} - {m:.6f})))".format(k=k, m=m)
        return (
            f"LCOX(supply) = {y0:.4f} + {delta:.6f} * "
            f"({sig.format(x='supply')} - {sig.format(x=f'{x0:.4f}')})"
        )
    if model == "sigma":
        lower = float(row["sigma_lower"])
        delta = float(row["sigma_delta"])
        k = float(row["sigma_steepness"])
        m = float(row["sigma_midpoint_Mt"])
        return (
            f"LCOX(supply) = {lower:.4f} + {delta:.6f} / (1 + exp(-{k:.6f} * (supply - {m:.6f})))"
        )
    raise ValueError(f"Unsupported fit_model for equation formatting: {model}")


def select_best_trace_fit(fit_summary: pd.DataFrame, region_col: str) -> pd.DataFrame:
    """Pick, per (region, product, year), the best of CANDIDATE_FIT_MODELS_FOR_SELECTION by R^2.

    Ties are broken by CANDIDATE_FIT_MODELS_FOR_SELECTION's order (log_linear > sigma_anchored >
    sigma). Only SELECTABLE_PRODUCTS (hbi, combined) are considered -- "steel" is excluded as a
    degenerate curve, same as A_10b's own FIT_PRODUCTS. Curves where every candidate has a NaN
    r_squared (too few points, non-positive anchor supply, etc.) are dropped -- there is nothing to
    select. Returns one row per curve with the winning model's parameters (other models' columns are
    NaN), the curve's anchor point, and a human-readable `fit_equation` string, so a consumer can
    evaluate the selected curve without needing to know about the other fit_model rows in fit_summary.
    """
    candidates = fit_summary[
        fit_summary["fit_model"].isin(CANDIDATE_FIT_MODELS_FOR_SELECTION)
        & fit_summary["product"].isin(SELECTABLE_PRODUCTS)
    ].copy()
    preference_rank = {name: rank for rank, name in enumerate(CANDIDATE_FIT_MODELS_FOR_SELECTION)}
    candidates["_pref_rank"] = candidates["fit_model"].map(preference_rank)

    selected_rows: list[pd.Series] = []
    for _, group in candidates.groupby([region_col, "product", "year"], dropna=False):
        scored = group.dropna(subset=["r_squared"])
        if scored.empty:
            continue
        best = scored.sort_values(["r_squared", "_pref_rank"], ascending=[False, True]).iloc[0]
        selected_rows.append(best)

    if not selected_rows:
        raise ValueError(
            "No curve had a valid R^2 for any candidate fit model -- nothing to select."
        )

    selected = pd.DataFrame(selected_rows).reset_index(drop=True)
    selected["fit_equation"] = selected.apply(_format_fit_equation, axis=1)
    selected = selected.rename(columns={"fit_model": "selected_fit_model"}).drop(
        columns=["_pref_rank"]
    )

    output_columns = [
        region_col,
        "product",
        "year",
        "selected_fit_model",
        "r_squared",
        "rmse",
        "mae",
        "n_observations",
        "min_supply_Mt",
        "max_supply_Mt",
        "min_cost_EUR_p_t",
        "max_cost_EUR_p_t",
        "anchor_cost_EUR_p_t",
        *_ALL_MODEL_SPECIFIC_COLUMNS,
        "fit_equation",
    ]
    selected = (
        selected[output_columns].sort_values([region_col, "product", "year"]).reset_index(drop=True)
    )

    return selected


# =============================================================
# ATLAS: file reading and fitting
# Aggregated/tidy columns and fit schema match REMIND's exactly (region_atlas aside).
# =============================================================


def process_atlas_trace_supply_curves(input_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read all ATLAS TRACE CSV files and return (tidy, working) dataframes.

    Columns match REMIND's aggregated table exactly (see process_remind_trace_supply_curves):
    region_atlas, product, year, demand_Mt, load_t_p_h, LCOX_EUR_p_t, supply_Mt, LCOX_incl_ore.
    `working` carries the same columns prior to column selection.
    """
    year_folders = _collect_year_folders(input_dir, "ATLAS")

    rows: list[dict] = []
    for year, year_folder in year_folders:
        csv_files = sorted(
            file_path
            for file_path in year_folder.glob("*.csv")
            if not file_path.stem.lower().endswith("_hydrogen")
        )
        if not csv_files:
            print(f"[WARN] No CSV files found in: {year_folder}")
            continue

        region_files: dict[str, dict[str, Path]] = {}
        for csv_file in csv_files:
            region, product = _parse_region_product(csv_file)
            region_files.setdefault(region, {})[product] = csv_file

        for region, products in sorted(region_files.items()):
            if "hbi" not in products or "steel" not in products:
                print(
                    f"[WARN] Skipping region '{region}' in {year_folder}: "
                    f"missing {'hbi' if 'hbi' not in products else 'steel'} file."
                )
                continue

            hbi_df = _load_product_csv(products["hbi"]).rename(columns={"lcox_EUR_p_t": "hbi_lcox"})
            steel_df = _load_product_csv(products["steel"]).rename(
                columns={"lcox_EUR_p_t": "steel_lcox"}
            )

            if hbi_df.empty or steel_df.empty:
                print(f"[WARN] No production_Mt values for region '{region}' in {year_folder}.")
                continue

            merged, n_hbi_fallback, n_steel_fallback = _merge_hbi_steel_nearest(hbi_df, steel_df)
            if n_hbi_fallback or n_steel_fallback:
                print(
                    f"[INFO] Region '{region}' in {year_folder}: hbi/steel production_Mt grids do not fully "
                    f"match ({len(hbi_df)} hbi rows, {len(steel_df)} steel rows, {len(merged)} total points). "
                    f"Filled {n_hbi_fallback} hbi and {n_steel_fallback} steel points via nearest-neighbor fallback."
                )

            for _, r in merged.iterrows():
                supply_mt = float(r["production_Mt"])
                load_t_p_h = supply_mt * 1_000_000 / 8760
                hbi_lcox = float(r["hbi_lcox"])
                steel_lcox = float(r["steel_lcox"])

                rows.append(
                    {
                        "region_atlas": region,
                        "product": "hbi",
                        "year": year,
                        "demand_Mt": supply_mt,
                        "load_t_p_h": load_t_p_h,
                        "LCOX_EUR_p_t": hbi_lcox,
                        "supply_Mt": supply_mt,
                        "LCOX_incl_ore": hbi_lcox + ORE_COST_EUR_PER_T,
                    }
                )
                rows.append(
                    {
                        "region_atlas": region,
                        "product": "steel",
                        "year": year,
                        "demand_Mt": supply_mt,
                        "load_t_p_h": load_t_p_h,
                        "LCOX_EUR_p_t": steel_lcox,
                        "supply_Mt": supply_mt,
                        "LCOX_incl_ore": steel_lcox + ORE_COST_EUR_PER_T,
                    }
                )
                rows.append(
                    {
                        "region_atlas": region,
                        "product": "combined",
                        "year": year,
                        "demand_Mt": supply_mt,
                        "load_t_p_h": load_t_p_h,
                        "LCOX_EUR_p_t": hbi_lcox + steel_lcox,
                        "supply_Mt": supply_mt,
                        "LCOX_incl_ore": hbi_lcox + steel_lcox + ORE_COST_EUR_PER_T,
                    }
                )

    if not rows:
        raise ValueError(f"No valid ATLAS TRACE data frames created from {input_dir}")

    working = pd.DataFrame(rows)
    working["product"] = pd.Categorical(
        working["product"], categories=["hbi", "steel", "combined"], ordered=True
    )
    working = working.sort_values(["region_atlas", "product", "supply_Mt"]).reset_index(drop=True)
    working["product"] = working["product"].astype(str)

    tidy = working[
        [
            "region_atlas",
            "product",
            "year",
            "demand_Mt",
            "load_t_p_h",
            "LCOX_EUR_p_t",
            "supply_Mt",
            "LCOX_incl_ore",
        ]
    ].reset_index(drop=True)

    return tidy, working


def fit_atlas_trace_supply_curves(working: pd.DataFrame) -> pd.DataFrame:
    """Fit OLS, exponential, and sigma curves for ATLAS TRACE supply curves."""
    return _fit_trace_curves(
        working, region_col="region_atlas", x_col="supply_Mt", y_col="LCOX_incl_ore"
    )


# =============================================================
# REMIND: file reading
# =============================================================


def process_remind_trace_supply_curves(input_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read all REMIND TRACE CSV files and return (tidy, aggregated) dataframes.

    REMIND's TRACE export is already 1:1 with REMIND's 12 H12 regions (including NEU, which
    previously had no TRACE data of its own and had to be mirrored from EUR) - no many-to-one
    aggregation across TRACE sub-regions is needed anymore. `aggregated` is identical to `tidy`,
    kept as a separate file for structural parity with the ATLAS workflow and as the A_10b
    plotting input.

    In addition to the standalone hbi/steel rows, a "combined" product is synthesized the same
    way ATLAS's is: hbi and steel are paired on the union of their production_Mt grids (see
    _merge_hbi_steel_nearest) and their LCOX summed. steel's marginal cost is quantity-independent
    (flat across the whole demand range), so its TRACE export is a single row; nearest-neighbor
    pairing broadcasts that constant onto hbi's own grid, giving a "combined" curve that varies
    with supply (unlike standalone "steel", which can't be fit from a single point).
    """
    year_folders = _collect_year_folders(input_dir, "REMIND")

    frames: list[pd.DataFrame] = []
    for year, year_folder in year_folders:
        csv_files = sorted(
            file_path
            for file_path in year_folder.glob("*.csv")
            if not file_path.stem.lower().endswith("_hydrogen")
        )
        if not csv_files:
            print(f"[WARN] No CSV files found in: {year_folder}")
            continue

        region_files: dict[str, dict[str, Path]] = {}
        for csv_file in csv_files:
            region, product = _parse_region_product(csv_file)
            region_files.setdefault(region, {})[product] = csv_file

            data = _load_csv(csv_file)
            if data.empty:
                print(f"[WARN] No production_Mt values for {region}/{product} in {year_folder}.")
                continue

            out = pd.DataFrame(
                {
                    "REMIND_region": region,
                    "product": product,
                    "year": year,
                    "demand_Mt": data["demand_t"] / 1_000_000,
                    "load_t_p_h": data["load_t_p_h"],
                    "LCOX_EUR_p_t": data["lcox_EUR_p_t"],
                }
            )
            out["supply_Mt"] = out["load_t_p_h"] * 8760 / 1_000_000
            out["LCOX_incl_ore"] = out["LCOX_EUR_p_t"] + ORE_COST_EUR_PER_T
            frames.append(out)

        for region, products in sorted(region_files.items()):
            if "hbi" not in products or "steel" not in products:
                continue

            hbi_df = _load_product_csv(products["hbi"]).rename(columns={"lcox_EUR_p_t": "hbi_lcox"})
            steel_df = _load_product_csv(products["steel"]).rename(
                columns={"lcox_EUR_p_t": "steel_lcox"}
            )
            if hbi_df.empty or steel_df.empty:
                continue

            merged, _, _ = _merge_hbi_steel_nearest(hbi_df, steel_df)
            combined = pd.DataFrame(
                {
                    "REMIND_region": region,
                    "product": "combined",
                    "year": year,
                    "demand_Mt": merged["production_Mt"],
                    "load_t_p_h": merged["production_Mt"] * 1_000_000 / 8760,
                    "LCOX_EUR_p_t": merged["hbi_lcox"] + merged["steel_lcox"],
                    "supply_Mt": merged["production_Mt"],
                }
            )
            combined["LCOX_incl_ore"] = combined["LCOX_EUR_p_t"] + ORE_COST_EUR_PER_T
            frames.append(combined)

    if not frames:
        raise ValueError(f"No valid REMIND TRACE data frames created from {input_dir}")

    tidy = pd.concat(frames, ignore_index=True)
    aggregated = tidy.copy()
    return tidy, aggregated


def fit_trace_supply_curves(aggregated: pd.DataFrame) -> pd.DataFrame:
    """Fit OLS, exponential, and sigma curves for REMIND TRACE supply curves."""
    return _fit_trace_curves(
        aggregated, region_col="REMIND_region", x_col="supply_Mt", y_col="LCOX_incl_ore"
    )


# --- MAIN ---


def main() -> None:
    """Main entry point for processing TRACE supply curves for REMIND or ATLAS regions."""
    import argparse

    parser = argparse.ArgumentParser(
        description=(
            "Process TRACE marginal-cost CSV files into tidy, aggregated, and fit parquet "
            "tables for REMIND or ATLAS regions. Uses Approach B: loads config directly."
        )
    )
    parser.add_argument(
        "region_map",
        type=Path,
        help="Path to combined REMIND+ATLAS region mapping CSV file (unused but kept for compatibility).",
    )
    parser.add_argument("output_tidy", type=Path, help="Path to output tidy parquet file.")
    parser.add_argument(
        "output_aggregated", type=Path, help="Path to output aggregated parquet file."
    )
    parser.add_argument("output_fit", type=Path, help="Path to output fit summary parquet file.")
    parser.add_argument(
        "output_selected_fit",
        type=Path,
        help=(
            "Path to output selected-fit parquet file: one row per curve, the best of "
            "log_linear/sigma_anchored/sigma by R^2 (see select_best_trace_fit)."
        ),
    )
    parser.add_argument(
        "output_aggregated_ext", type=Path, help="Path to external output aggregated parquet file."
    )
    parser.add_argument(
        "output_fit_ext", type=Path, help="Path to external output fit summary parquet file."
    )
    parser.add_argument(
        "output_selected_fit_ext",
        type=Path,
        help="Path to external output selected-fit parquet file.",
    )
    parser.add_argument(
        "--region-type",
        type=str,
        required=True,
        choices=["REMIND", "ATLAS"],
        help="Region type to process.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=TRACE_INPUT_DIR,
        help="Directory containing TRACE CSV files. Defaults to config/paths.py TRACE_INPUT.",
    )
    args = parser.parse_args()

    if args.region_type == "ATLAS":
        region_col = "region_atlas"
        tidy, working = process_atlas_trace_supply_curves(args.input_dir)
        aggregated = tidy.copy()
        fit_summary = fit_atlas_trace_supply_curves(working)
    else:
        region_col = "REMIND_region"
        tidy, aggregated = process_remind_trace_supply_curves(args.input_dir)
        fit_summary = fit_trace_supply_curves(aggregated)

    selected_fit = select_best_trace_fit(fit_summary, region_col)

    args.output_tidy.parent.mkdir(parents=True, exist_ok=True)
    tidy.to_parquet(args.output_tidy, index=False)
    args.output_aggregated.parent.mkdir(parents=True, exist_ok=True)
    aggregated.to_parquet(args.output_aggregated, index=False)
    args.output_fit.parent.mkdir(parents=True, exist_ok=True)
    fit_summary.to_parquet(args.output_fit, index=False)
    args.output_selected_fit.parent.mkdir(parents=True, exist_ok=True)
    selected_fit.to_parquet(args.output_selected_fit, index=False)

    if args.output_aggregated_ext != args.output_aggregated:
        args.output_aggregated_ext.parent.mkdir(parents=True, exist_ok=True)
        aggregated.to_parquet(args.output_aggregated_ext, index=False)
    if args.output_fit_ext != args.output_fit:
        args.output_fit_ext.parent.mkdir(parents=True, exist_ok=True)
        fit_summary.to_parquet(args.output_fit_ext, index=False)
    if args.output_selected_fit_ext != args.output_selected_fit:
        args.output_selected_fit_ext.parent.mkdir(parents=True, exist_ok=True)
        selected_fit.to_parquet(args.output_selected_fit_ext, index=False)

    years = sorted(tidy["year"].unique())
    print(f"Processed {args.region_type} TRACE data for years: {years}")
    print(f"Wrote {len(tidy):,} rows to {args.output_tidy}")
    print(f"Wrote {len(aggregated):,} rows to {args.output_aggregated}")
    print(f"Wrote {len(fit_summary):,} rows to {args.output_fit}")
    print(f"Wrote {len(selected_fit):,} rows to {args.output_selected_fit}")
    print(
        f"Selected fit_model counts: {selected_fit['selected_fit_model'].value_counts().to_dict()}"
    )


if __name__ == "__main__":
    main()
