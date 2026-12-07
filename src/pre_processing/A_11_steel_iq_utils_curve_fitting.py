# ============================================================================
# Shared Steel-iq supply-curve fitting + best-fit selection
# ============================================================================
"""Curve-fitting and best-fit-selection utilities shared by A_11b (today's WorldSteel-anchored
fitter, unchanged) and A_11d (the zero-anchored, multi-model, best-fit-selected + REMIND/ATLAS
future-year-projection pipeline).

Two independent pieces:

1. `_prepare_steel_iq_prices` -- builds the (cumulative capacity Mt, price EUR/t) price ladder
   per (mode, region) from a merged Steel-iq CSV (A_11a's output), prepending a Mt=0 anchor point
   at each group's own cheapest price. Relocated here from A_11b_steel_iq_supply_curves.py
   verbatim (A_11b re-imports it from here, so its own behavior is unchanged) so A_11d can reuse
   it without duplicating it a third time.

2. Eight candidate functional forms (ols, exp, power, sigmoid -- each "free", all parameters fit,
   and "anchored", constrained to pass exactly through (Mt=0, y0) where y0 is the curve's own
   cheapest observed price) plus `select_best_fit`, a hierarchy-of-preferences selection rule
   among the four exp/power candidates (ols and sigmoid are fit for comparison only, never
   eligible: a linear curve is not strictly convex, a sigmoid is not convex at all).
   No WorldSteel/A_4 quantity stretch anywhere in this half of the module -- every fit is against
   the raw price ladder as-is, per the user's instruction that the old A_4-based q_max anchor
   doesn't apply to this methodology.

   Design principle for the anchored/free pairing: each shape has one parameter that plays the
   role of "value at x=0" (the additive constant for ols/power, the scale for exp, an implicit
   role for sigmoid handled via the same y0+f(x)-f(0) construction used throughout). The anchored
   version fixes that parameter to y0; the free version leaves it to be fit like any other
   parameter.

   Selection algorithm (`select_best_fit`): rank the four eligible candidates by R^2, descending.
   Take the top one and check its own validity condition (below). If it passes, select it -- done.
   If it fails, drop it from the pool and repeat with whatever is now the top of the remaining
   pool. If no candidate passes, no model is selected (None) -- in practice only flat ladders
   (every price identical, e.g. a single-plant region), which no strictly convex curve can
   represent; A_11d gives those a synthetic exp curve and drops any other such curve.

   Validity conditions, one per model (evaluated against the curve's own price floor y0, taken
   straight from the curve's own ladder). Every eligible fit must be strictly convex AND
   increasing in Mt:

     exp_free       : value at Mt=0 (the fitted scale a) >= y0  AND  a > 0, b > 0
     exp_anchored   : b > 0 (scale = y0 > 0 by construction)
     power_free     : value at Mt=0 (= c, since p > 1) >= y0  AND  a > 0, p > 1
     power_anchored : a > 0, p > 1 (price floor is automatic by construction)

   For y = a*exp(b*x): y' = a*b*exp(b*x), y'' = a*b^2*exp(b*x), so increasing and strictly convex
   iff a > 0 and b > 0. For y = c + a*x^p (x>0): y' = a*p*x^(p-1), y'' = a*p*(p-1)*x^(p-2), so
   increasing and strictly convex iff a > 0 and p > 1 (p < 0 with a > 0 is convex but falling;
   p = 1 is linear). "Increasing" is also checked on the curve's own scale: the fitted price
   rise over [0, x_max] must exceed 1e-6 * y0, so fits to flat ladders (b ~ 0 or a ~ 0 up to
   optimizer noise) are rejected, while a legitimately tiny a or b on a long Mt axis is not.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit

# ---------------------------------------------------------------------------
# Price ladder construction (relocated here from A_11b_steel_iq_supply_curves.py)
# ---------------------------------------------------------------------------


def _prepare_steel_iq_prices(steel_iq: pd.DataFrame, region_col: str) -> pd.DataFrame:
    """Prepare Steel-iq price ladder with cumulative capacity by (mode, region).

    Carries each mode's own `year` through (constant within a mode - enforced upstream by
    A_11a - since different modes/scenarios may be sourced from different Steel-iq run years).
    """
    required = {"mode", region_col, "production_cost_eur_per_t", "capacity_kt_y", "year"}
    missing = required.difference(steel_iq.columns)
    if missing:
        raise KeyError(f"Missing columns in Steel-iq input: {sorted(missing)}")

    data = steel_iq.copy()
    data["capacity_kt_y"] = pd.to_numeric(data["capacity_kt_y"], errors="coerce")
    data["production_cost_eur_per_t"] = pd.to_numeric(
        data["production_cost_eur_per_t"], errors="coerce"
    )
    data = data.dropna(
        subset=["mode", region_col, "production_cost_eur_per_t", "capacity_kt_y", "year"]
    )

    mode_years = data.groupby("mode")["year"].nunique()
    inconsistent = mode_years[mode_years > 1]
    if not inconsistent.empty:
        raise ValueError(
            f"Steel-iq input has more than one 'year' within a single mode: "
            f"{sorted(inconsistent.index)}"
        )

    ladder = (
        data.groupby(["mode", region_col, "production_cost_eur_per_t"], as_index=False)
        .agg(capacity_kt_y=("capacity_kt_y", "sum"), year=("year", "first"))
        .sort_values(["mode", region_col, "production_cost_eur_per_t"])
        .reset_index(drop=True)
    )
    ladder = ladder.rename(columns={"production_cost_eur_per_t": "total_cost_eur_per_t"})
    ladder["capacity_Mt_y"] = ladder["capacity_kt_y"] / 1000.0
    ladder["steel_iq_cumulative_supply_Mt"] = ladder.groupby(["mode", region_col])[
        "capacity_Mt_y"
    ].cumsum()

    # Prepend a Mt=0 anchor per (mode, region) at that group's lowest cost - production begins
    # at zero output at the cheapest plant's price, rather than the curve's first point already
    # sitting at that plant's own capacity.
    zero_points = ladder.groupby(["mode", region_col], as_index=False).head(1).copy()
    zero_points["capacity_kt_y"] = 0.0
    zero_points["capacity_Mt_y"] = 0.0
    zero_points["steel_iq_cumulative_supply_Mt"] = 0.0
    ladder = pd.concat([zero_points, ladder], ignore_index=True)
    ladder = ladder.sort_values(
        ["mode", region_col, "total_cost_eur_per_t", "steel_iq_cumulative_supply_Mt"]
    ).reset_index(drop=True)

    ladder["price_rank"] = ladder.groupby(["mode", region_col]).cumcount() + 1
    return ladder


# ---------------------------------------------------------------------------
# Fit metrics
# ---------------------------------------------------------------------------


def _metrics(y: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    valid = np.isfinite(y) & np.isfinite(y_pred)
    if valid.sum() == 0:
        return {"r_squared": np.nan, "rmse": np.nan, "mae": np.nan}
    y, y_pred = y[valid], y_pred[valid]
    resid = y - y_pred
    ss_res = float(np.sum(resid**2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    if ss_tot > 0:
        r2 = 1.0 - ss_res / ss_tot
    else:
        # y itself has zero variance (every observed price identical) -- R^2's usual denominator
        # is 0/0, but a model that reproduces that constant exactly (ss_res ~ 0 too) is a perfect
        # fit in every meaningful sense, so call that 1.0 rather than NaN; a model that somehow
        # still misses is a genuine failure, not a trivial undefined-ratio case.
        r2 = 1.0 if ss_res < 1e-6 else float("nan")
    return {
        "r_squared": r2,
        "rmse": float(np.sqrt(np.mean(resid**2))),
        "mae": float(np.mean(np.abs(resid))),
    }


def _fail(n: int, n_params: int) -> dict:
    return {
        "r_squared": np.nan,
        "rmse": np.nan,
        "mae": np.nan,
        "n_observations": n,
        "n_params": n_params,
        "params": {},
        "predict": None,
    }


# ---------------------------------------------------------------------------
# ols: y = a + b*x   (free, 2 params)   |   y = y0 + b*x   (anchored, 1 param)
# ---------------------------------------------------------------------------


def fit_ols_free(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 2:
        return _fail(n, 2)
    b, a = np.polyfit(x, y, 1)
    predict = lambda grid: a + b * grid  # noqa: E731
    m = _metrics(y, predict(x))
    return {
        **m,
        "n_observations": n,
        "n_params": 2,
        "params": {"a": float(a), "b": float(b)},
        "predict": predict,
    }


def fit_ols_anchored(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 2:
        return _fail(n, 1)
    y0 = float(y[0])
    denom = float(np.sum(x**2))
    if denom == 0:
        return _fail(n, 1)
    b = float(np.sum(x * (y - y0)) / denom)
    predict = lambda grid: y0 + b * grid  # noqa: E731
    m = _metrics(y, predict(x))
    return {
        **m,
        "n_observations": n,
        "n_params": 1,
        "params": {"y0": y0, "b": b},
        "predict": predict,
    }


# ---------------------------------------------------------------------------
# exp: y = a*exp(b*x)   (free, 2 params)   |   y = y0*exp(b*x)   (anchored, 1 param)
# ---------------------------------------------------------------------------


def fit_exp_free(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 2 or np.any(y <= 0):
        return _fail(n, 2)

    def model(x, a, b):
        return a * np.exp(b * x)

    log_fit = np.polyfit(x, np.log(y), 1)
    p0 = [float(np.exp(log_fit[1])), float(log_fit[0])]
    try:
        params, _ = curve_fit(model, x, y, p0=p0, maxfev=50_000)
    except Exception:
        return _fail(n, 2)
    a, b = float(params[0]), float(params[1])
    predict = lambda grid: model(grid, a, b)  # noqa: E731
    m = _metrics(y, predict(x))
    return {
        **m,
        "n_observations": n,
        "n_params": 2,
        "params": {"a": a, "b": b},
        "predict": predict,
    }


def fit_exp_anchored(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 2 or np.any(y <= 0):
        return _fail(n, 1)
    y0 = float(y[0])
    if y0 <= 0:
        return _fail(n, 1)
    # y = y0*exp(b x)  =>  ln(y/y0) = b x -- closed-form regression through the origin.
    denom = float(np.sum(x**2))
    if denom == 0:
        return _fail(n, 1)
    b = float(np.sum(x * np.log(y / y0)) / denom)
    predict = lambda grid: y0 * np.exp(b * grid)  # noqa: E731
    m = _metrics(y, predict(x))
    return {
        **m,
        "n_observations": n,
        "n_params": 1,
        "params": {"y0": y0, "b": b},
        "predict": predict,
    }


# ---------------------------------------------------------------------------
# sigmoid: y = L + D/(1+exp(-k(x-m)))   (free, 4 params)
#          y = y0 + D*(sig(x)-sig(0))   (anchored, 3 params)
# Fit for comparison only -- never eligible in select_best_fit.
# ---------------------------------------------------------------------------


def fit_sigma_free(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 4:
        return _fail(n, 4)

    def model(x, L, D, k, m):
        return L + D / (1.0 + np.exp(-k * (x - m)))

    p0 = [
        float(np.min(y)),
        float(max(np.ptp(y), 1e-6)),
        1.0 / max(float(np.std(x)), 1e-6),
        float(np.median(x)),
    ]
    bounds = ([0.0, 0.0, 1e-8, -np.inf], [np.inf, np.inf, np.inf, np.inf])
    try:
        params, _ = curve_fit(model, x, y, p0=p0, bounds=bounds, maxfev=50_000)
    except Exception:
        return _fail(n, 4)
    L, D, k, m = [float(v) for v in params]
    predict = lambda grid: model(grid, L, D, k, m)  # noqa: E731
    metrics = _metrics(y, predict(x))
    return {
        **metrics,
        "n_observations": n,
        "n_params": 4,
        "params": {"L": L, "D": D, "k": k, "m": m},
        "predict": predict,
    }


def fit_sigma_anchored(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 3:
        return _fail(n, 3)
    y0 = float(y[0])

    def sig(v, k, m):
        return 1.0 / (1.0 + np.exp(-k * (v - m)))

    def model(x, D, k, m):
        return y0 + D * (sig(x, k, m) - sig(0.0, k, m))

    p0 = [float(max(np.ptp(y), 1e-6)), 1.0 / max(float(np.std(x)), 1e-6), float(np.median(x))]
    bounds = ([0.0, 1e-8, -np.inf], [np.inf, np.inf, np.inf])
    try:
        params, _ = curve_fit(model, x, y, p0=p0, bounds=bounds, maxfev=50_000)
    except Exception:
        return _fail(n, 3)
    D, k, m = [float(v) for v in params]
    predict = lambda grid: model(grid, D, k, m)  # noqa: E731
    metrics = _metrics(y, predict(x))
    return {
        **metrics,
        "n_observations": n,
        "n_params": 3,
        "params": {"y0": y0, "D": D, "k": k, "m": m},
        "predict": predict,
    }


# ---------------------------------------------------------------------------
# power: y = c + a*x^p   (free, 3 params)   |   y = y0 + a*x^p, p>0   (anchored, 2 params)
# ---------------------------------------------------------------------------


def fit_power_free(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 3:
        return _fail(n, 3)

    def model(x, c, a, p):
        return c + a * np.power(x, p)

    p0 = [float(y[0]), 1.0, 0.5]
    try:
        params, _ = curve_fit(
            model,
            x,
            y,
            p0=p0,
            maxfev=50_000,
            bounds=([-np.inf, -np.inf, -10], [np.inf, np.inf, 10]),
        )
    except Exception:
        return _fail(n, 3)
    c, a, p = [float(v) for v in params]
    predict = lambda grid: model(np.maximum(grid, 1e-12), c, a, p)  # noqa: E731
    metrics = _metrics(y, predict(x))
    return {
        **metrics,
        "n_observations": n,
        "n_params": 3,
        "params": {"c": c, "a": a, "p": p},
        "predict": predict,
    }


def fit_power_anchored(x: np.ndarray, y: np.ndarray) -> dict:
    n = len(x)
    if n < 2:
        return _fail(n, 2)
    y0 = float(y[0])

    def model(x, a, p):
        return y0 + a * np.power(x, p)

    p0 = [1.0, 0.5]
    try:
        params, _ = curve_fit(
            model, x, y, p0=p0, maxfev=50_000, bounds=([-np.inf, 1e-6], [np.inf, 10])
        )
    except Exception:
        return _fail(n, 2)
    a, p = float(params[0]), float(params[1])
    predict = lambda grid: y0 + a * np.power(np.maximum(grid, 0.0), p)  # noqa: E731
    metrics = _metrics(y, predict(x))
    return {
        **metrics,
        "n_observations": n,
        "n_params": 2,
        "params": {"y0": y0, "a": a, "p": p},
        "predict": predict,
    }


# ---------------------------------------------------------------------------
MODEL_FUNCS: dict[str, Callable[[np.ndarray, np.ndarray], dict]] = {
    "ols_free": fit_ols_free,
    "ols_anchored": fit_ols_anchored,
    "exp_free": fit_exp_free,
    "exp_anchored": fit_exp_anchored,
    "sigma_free": fit_sigma_free,
    "sigma_anchored": fit_sigma_anchored,
    "power_free": fit_power_free,
    "power_anchored": fit_power_anchored,
}

# Display order: each shape's free/anchored pair adjacent.
MODEL_ORDER = list(MODEL_FUNCS.keys())


def fit_all(x: np.ndarray, y: np.ndarray) -> dict[str, dict]:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    out = {}
    for name, fn in MODEL_FUNCS.items():
        try:
            out[name] = fn(x, y)
        except Exception as exc:
            out[name] = {**_fail(len(x), np.nan), "error": str(exc)}
    return out


# ---------------------------------------------------------------------------
# Best-fit selection: hierarchy of preferences among the four exp/power candidates.
# ols_* (linear, not strictly convex) and sigma_* (not convex) are fit for comparison only,
# never selectable.
# ---------------------------------------------------------------------------

CANDIDATE_MODELS = [
    "exp_free",
    "exp_anchored",
    "power_free",
    "power_anchored",
]

_TOL = 1e-9
# Minimum price rise over the curve, relative to y0, for a fit to count as increasing. Scale-free
# on purpose: a and b depend on the Mt axis (a power fit over ~1,000 Mt with p ~ 4 has a ~ 1e-10
# yet rises ~100 EUR/t), while a fit to a flat ladder rises by optimizer noise only.
_MIN_REL_RISE = 1e-6


def _rises(rise: float, y0: float) -> bool:
    return bool(rise > _MIN_REL_RISE * max(abs(y0), 1.0))


def _exp_convex_increasing(a: float, b: float, y0: float, x_max: float) -> bool:
    return a > 0 and b > 0 and _rises(a * np.expm1(b * x_max), y0)


def _power_convex_increasing(a: float, p: float, y0: float, x_max: float) -> bool:
    return a > 0 and p > 1 + _TOL and _rises(a * x_max**p, y0)


def is_valid(model_name: str, params: dict, y0: float, x_max: float) -> bool:
    """Check model_name's own validity condition, given its fitted params, the curve's price
    floor y0 (cheapest observed price) and its largest quantity x_max: strictly convex,
    increasing over [0, x_max], and not starting below y0 at Mt=0."""
    if model_name == "exp_free":
        a, b = params["a"], params["b"]
        return a >= y0 - _TOL and _exp_convex_increasing(a, b, y0, x_max)
    if model_name == "exp_anchored":
        return _exp_convex_increasing(params["y0"], params["b"], y0, x_max)
    if model_name == "power_free":
        c, a, p = params["c"], params["a"], params["p"]
        # With p > 1 the curve's value at Mt=0 is c.
        return _power_convex_increasing(a, p, y0, x_max) and c >= y0 - _TOL
    if model_name == "power_anchored":
        return _power_convex_increasing(params["a"], params["p"], y0, x_max)
    raise ValueError(f"Unknown model for best-fit selection: {model_name}")


def select_best_fit(
    fits: dict[str, dict], y0: float, x_max: float
) -> tuple[str | None, list[tuple[str, str]]]:
    """Return (selected_model_name, trace). trace is [(model, 'no fit'|'fail'|'pass'), ...] in
    the order each candidate was tried, for auditability. selected_model_name is None when no
    candidate is strictly convex and increasing (e.g. a flat ladder)."""
    pool = list(CANDIDATE_MODELS)
    trace: list[tuple[str, str]] = []
    while pool:
        r2_remaining = {m: fits[m].get("r_squared", np.nan) for m in pool}
        r2_remaining = {m: (r2 if np.isfinite(r2) else -np.inf) for m, r2 in r2_remaining.items()}
        top = max(r2_remaining, key=r2_remaining.get)
        if r2_remaining[top] == -np.inf:
            trace.append((top, "no fit"))
            pool.remove(top)
            continue
        valid = is_valid(top, fits[top].get("params", {}), y0, x_max)
        trace.append((top, "pass" if valid else "fail"))
        if valid:
            return top, trace
        pool.remove(top)
    return None, trace
