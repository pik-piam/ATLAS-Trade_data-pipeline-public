"""Plot Steel-iq supply curves as original points, fitted curves, and horizontally stretched curves.

Mirrors A_9c_gsct_supply_curves_plots.py.

Workflow visualization:
- Summary pages first (one per model across all regions)
- Region pages after (3 panels: linear, exp, sigma)
- Each panel shows original Steel-iq points, the original fit, and the same fit stretched
    horizontally so that the Steel-iq q_max maps to Worldsteel q_max without refitting prices.

Inputs come from A_11b_steel_iq_supply_curves.py outputs, which carry a `mode` column (scenario
variants). One PDF is written per mode into the given output directory.

This is Stage A_11c of the ATLAS-Trade data pipeline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()

# Add repo root to path (for config and utils)
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))


MODEL_COLORS = {
    "linear": "#2A6FBB",
    "exp": "#D67A1F",
    "sigma": "#2E8B57",
}

MODEL_LINESTYLES = {
    "linear": ":",
    "exp": "--",
    "sigma": "-.",
}


def _stretch_quantity(
    q: np.ndarray, q_min: float, q_steel_iq_max: float, q_worldsteel_max: float
) -> np.ndarray:
    span_steel_iq = q_steel_iq_max - q_min
    if not np.isfinite(span_steel_iq) or span_steel_iq <= 1e-12:
        return np.full_like(q, np.nan, dtype=float)
    stretch = (q_worldsteel_max - q_min) / span_steel_iq
    return q_min + (q - q_min) * stretch


def _sample_q_grid(q_min: float, q_max: float, n: int = 200) -> np.ndarray:
    if not np.isfinite(q_min) or not np.isfinite(q_max) or q_max <= q_min:
        return np.full(n, np.nan, dtype=float)
    return np.linspace(q_min, q_max, n)


def _sigma_s(q: np.ndarray, k: float, m: float) -> np.ndarray:
    z = np.clip(-k * (q - m), -700, 700)
    return 1.0 / (1.0 + np.exp(z))


def _price_from_quantity(
    model: str, q: np.ndarray, param_row: pd.Series, region_col: str
) -> np.ndarray:
    """Calculate price from quantity for a given model and parameter row."""
    q = np.asarray(q, dtype=float)
    if model == "linear":
        slope = float(param_row.get("linear_slope_eur_per_t_per_Mt", np.nan))
        intercept = float(param_row.get("linear_intercept_eur_per_t", np.nan))
        if not np.isfinite(slope) or not np.isfinite(intercept):
            return np.full_like(q, np.nan, dtype=float)
        return slope * q + intercept

    if model == "exp":
        scale = float(param_row.get("exp_scale", np.nan))
        rate = float(param_row.get("exp_rate", np.nan))
        if not np.isfinite(scale) or not np.isfinite(rate) or scale <= 0:
            return np.full_like(q, np.nan, dtype=float)
        return scale * np.exp(rate * q)

    k = float(param_row.get("sigma_steepness", np.nan))
    m = float(param_row.get("sigma_midpoint_Mt", np.nan))
    p_min = float(param_row.get("p_min_anchor_eur_per_t", np.nan))
    p_max = float(param_row.get("p_max_anchor_eur_per_t", np.nan))
    q_min = float(param_row.get("q_min_anchor_Mt", np.nan))
    q_steel_iq_max = float(param_row.get("q_steel_iq_max_Mt", np.nan))
    if not all(np.isfinite(v) for v in [k, m, p_min, p_max, q_min, q_steel_iq_max]):
        return np.full_like(q, np.nan, dtype=float)

    s_min = float(_sigma_s(np.array([q_min]), k, m)[0])
    s_max = float(_sigma_s(np.array([q_steel_iq_max]), k, m)[0])
    denom = s_max - s_min
    if not np.isfinite(denom) or abs(denom) < 1e-12:
        return np.full_like(q, np.nan, dtype=float)

    s_q = _sigma_s(q, k, m)
    ratio = (s_q - s_min) / denom
    return p_min + (p_max - p_min) * ratio


def _compute_r2(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    valid = np.isfinite(y_true) & np.isfinite(y_pred)
    if valid.sum() == 0:
        return float("nan")
    y_true = y_true[valid]
    y_pred = y_pred[valid]
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    if ss_tot <= 0:
        return float("nan")
    return 1.0 - ss_res / ss_tot


def _format_param_text(param_row: pd.Series, model: str, r2: float, region_col: str) -> str:
    """Format parameter text for plot annotation."""
    q_min = float(param_row.get("q_min_anchor_Mt", np.nan))
    q_steel_iq_max = float(param_row.get("q_steel_iq_max_Mt", np.nan))
    q_max = float(param_row.get("q_max_anchor_Mt", np.nan))
    stretch = float(param_row.get("stretch_factor", np.nan))
    source = str(param_row.get("q_max_source", "")).replace("production_", "")
    source_tag = source if source else "base"
    region = str(param_row.get(region_col, ""))

    if model == "linear":
        slope = float(param_row.get("linear_slope_eur_per_t_per_Mt", np.nan))
        intercept = float(param_row.get("linear_intercept_eur_per_t", np.nan))
        return (
            f"{region} {model.upper()} ({source_tag})\n"
            f"q: {q_min:.2f} -> {q_steel_iq_max:.2f} -> {q_max:.2f}\n"
            f"stretch={stretch:.2f}x\n"
            f"s={slope:.4f}, i={intercept:.2f}\n"
            f"R^2={r2:.4f}"
        )

    if model == "exp":
        scale = float(param_row.get("exp_scale", np.nan))
        rate = float(param_row.get("exp_rate", np.nan))
        return (
            f"{region} {model.upper()} ({source_tag})\n"
            f"q: {q_min:.2f} -> {q_steel_iq_max:.2f} -> {q_max:.2f}\n"
            f"stretch={stretch:.2f}x\n"
            f"a={scale:.2f}, b={rate:.4f}\n"
            f"R^2={r2:.4f}"
        )

    k = float(param_row.get("sigma_steepness", np.nan))
    m_val = float(param_row.get("sigma_midpoint_Mt", np.nan))
    mse = float(param_row.get("sigma_objective_mse", np.nan))
    return (
        f"{region} {model.upper()} ({source_tag})\n"
        f"q: {q_min:.2f} -> {q_steel_iq_max:.2f} -> {q_max:.2f}\n"
        f"stretch={stretch:.2f}x\n"
        f"m={m_val:.2f}, k={k:.4f}, mse={mse:.2f}\n"
        f"R^2={r2:.4f}"
    )


def _plot_equations_page(pdf: PdfPages, route_group: str) -> None:
    fig, ax = plt.subplots(1, 1, figsize=(12.5, 8))
    ax.axis("off")

    title = "Fitting Equations Used"
    intro = (
        f"Fits are estimated in the original Steel-iq domain ({route_group}; quantity = cumulative "
        "Steel-iq capacity).\n"
        "The stretched curve is a horizontal transform only: prices are unchanged and quantities are scaled."
    )

    eq_linear = "Linear fit\n" "p(q) = s q + i"
    eq_exp = "Exponential fit\n" "p(q) = a exp(b q)"
    eq_sigma = (
        "Sigma fit\n"
        "s(q) = 1 / (1 + exp(-k(q - m)))\n"
        "p(q) = p_min + (p_max - p_min) * (s(q) - s(q_min)) / (s(q_steel_iq_max) - s(q_min))"
    )
    eq_stretch = (
        "Horizontal stretch\n"
        "q_stretched = q_min + (q - q_min) * (q_max - q_min) / (q_steel_iq_max - q_min)"
    )
    r2_text = "Goodness of fit in annotation boxes: R^2 = 1 - SS_res / SS_tot, computed on original Steel-iq points."

    ax.text(0.03, 0.94, title, fontsize=18, fontweight="bold", va="top", ha="left")
    ax.text(0.03, 0.86, intro, fontsize=11, va="top", ha="left")
    ax.text(0.03, 0.70, eq_linear, fontsize=12, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.54, eq_exp, fontsize=12, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.37, eq_sigma, fontsize=12, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.16, eq_stretch, fontsize=12, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.04, r2_text, fontsize=10, va="bottom", ha="left")

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def _plot_summary_page(
    pdf: PdfPages,
    points: pd.DataFrame,
    params: pd.DataFrame,
    model: str,
    year: int,
    category: str,
    route_group: str,
    region_col: str,
) -> None:
    fig, ax = plt.subplots(1, 1, figsize=(12.5, 8))

    subset_points = points[
        (points["fit_model"] == model) & (points["year"] == year) & (points["category"] == category)
    ].copy()
    subset_params = params[
        (params["fit_model"] == model) & (params["year"] == year) & (params["category"] == category)
    ].copy()

    regions = sorted(subset_points[region_col].dropna().unique().tolist())
    if not regions:
        plt.close(fig)
        return

    cmap = plt.get_cmap("tab20", max(len(regions), 1))
    for idx, region in enumerate(regions):
        curve = subset_points[subset_points[region_col] == region].sort_values(
            "steel_iq_cumulative_supply_Mt"
        )
        param_rows = subset_params[subset_params[region_col] == region]
        if curve.empty or param_rows.empty:
            continue

        param = param_rows.iloc[0]
        color = cmap(idx)
        q_points = curve["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)
        p_points = curve["total_cost_eur_per_t"].to_numpy(dtype=float)
        q_min = float(param.get("q_min_anchor_Mt", np.nan))
        q_steel_iq_max = float(param.get("q_steel_iq_max_Mt", np.nan))
        q_max = float(param.get("q_max_anchor_Mt", np.nan))
        q_grid = _sample_q_grid(q_min, q_steel_iq_max)
        p_fit = _price_from_quantity(model, q_grid, param, region_col)
        q_fit_stretched = _stretch_quantity(q_grid, q_min, q_steel_iq_max, q_max)

        ax.plot(
            q_points,
            p_points,
            color=color,
            linestyle="-",
            linewidth=1.1,
            marker="o",
            markersize=2.8,
            alpha=0.35,
            label=f"{region}",
        )
        ax.plot(
            q_grid,
            p_fit,
            color=color,
            linestyle=MODEL_LINESTYLES.get(model, "--"),
            linewidth=1.5,
            alpha=0.8,
        )
        ax.plot(
            q_fit_stretched,
            p_fit,
            color=color,
            linestyle="-",
            linewidth=1.8,
            alpha=0.9,
        )

    ax.set_title(
        f"Original and stretched fits by region - {year} {model.upper()} ({category}, {route_group})"
    )
    ax.set_xlabel("Supply [Mt/y]")
    ax.set_ylabel("Cost [EUR/t]")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper right", fontsize=7, ncol=2, frameon=True)
    footer = (
        "Solid line: stretched fit. Dashed line: original fit. "
        "Pointed line: original Steel-iq price-capacity points."
    )
    fig.text(0.99, 0.01, footer, ha="right", va="bottom", fontsize=8)

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def _plot_region_page(
    pdf: PdfPages,
    region: str,
    points_region: pd.DataFrame,
    params_region: pd.DataFrame,
    year: int,
    category: str,
    region_col: str,
) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(18, 5.8))
    fig.suptitle(f"Steel-iq original fit and stretched fit - {region_col}: {region}", fontsize=14)

    for ax, model in zip(axes, ["linear", "exp", "sigma"]):
        curve = points_region[
            (points_region["fit_model"] == model)
            & (points_region["year"] == year)
            & (points_region["category"] == category)
        ].sort_values("steel_iq_cumulative_supply_Mt")
        if curve.empty:
            continue

        params_row = params_region[
            (params_region["fit_model"] == model)
            & (params_region["year"] == year)
            & (params_region["category"] == category)
            & (params_region[region_col] == region)
        ]
        if params_row.empty:
            continue
        param = params_row.iloc[0]

        q_points = curve["steel_iq_cumulative_supply_Mt"].to_numpy(dtype=float)
        p_points = curve["total_cost_eur_per_t"].to_numpy(dtype=float)
        q_min = float(param.get("q_min_anchor_Mt", np.nan))
        q_steel_iq_max = float(param.get("q_steel_iq_max_Mt", np.nan))
        q_max = float(param.get("q_max_anchor_Mt", np.nan))
        q_grid = _sample_q_grid(q_min, q_steel_iq_max)
        p_fit = _price_from_quantity(model, q_grid, param, region_col)
        q_fit_stretched = _stretch_quantity(q_grid, q_min, q_steel_iq_max, q_max)
        p_hat_points = _price_from_quantity(model, q_points, param, region_col)
        r2 = _compute_r2(p_points, p_hat_points)

        ax.plot(
            q_points,
            p_points,
            color="#666666",
            linestyle="-",
            linewidth=1.3,
            marker="o",
            markersize=3.0,
            alpha=0.70,
            label="original Steel-iq points",
        )
        ax.plot(
            q_grid,
            p_fit,
            color=MODEL_COLORS.get(model, "#444444"),
            linestyle=MODEL_LINESTYLES.get(model, "--"),
            linewidth=2.0,
            marker="o",
            markersize=2.2,
            alpha=0.95,
            label="original fit",
        )
        ax.plot(
            q_fit_stretched,
            p_fit,
            color=MODEL_COLORS.get(model, "#444444"),
            linestyle="-",
            linewidth=2.3,
            alpha=0.95,
            label="stretched fit",
        )

        if np.isfinite(q_steel_iq_max):
            ax.axvline(q_steel_iq_max, color="#999999", linestyle=":", linewidth=1.0, alpha=0.8)
        if np.isfinite(q_max):
            ax.axvline(
                q_max,
                color=MODEL_COLORS.get(model, "#444444"),
                linestyle="--",
                linewidth=1.2,
                alpha=0.65,
            )

        ax.text(
            0.02,
            0.98,
            _format_param_text(param, model, r2, region_col),
            transform=ax.transAxes,
            va="top",
            ha="left",
            fontsize=8,
            bbox=dict(boxstyle="round", facecolor="white", alpha=0.82),
        )
        ax.set_title(model.upper())
        ax.set_xlabel("Supply [Mt/y]")
        ax.set_ylabel("Cost [EUR/t]")
        ax.grid(alpha=0.25)
        ax.legend(loc="best", fontsize=7)

    fig.subplots_adjust(wspace=0.35, top=0.84)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def create_pdf(
    points: pd.DataFrame,
    params: pd.DataFrame,
    output_pdf: Path,
    year: int,
    category: str,
    route_group: str,
    region_type: str,
) -> Path:
    """Create Steel-iq supply curve PDF plots for one mode's points/params."""
    output_pdf = Path(output_pdf)

    # Determine region column based on region_type
    # A_11b outputs use 'ATLAS_CODE' for ATLAS and 'remind_region' for REMIND
    region_col = "ATLAS_CODE" if region_type == "ATLAS" else "remind_region"

    models = ["linear", "exp", "sigma"]
    points = points[points["fit_model"].isin(models)].copy()
    params = params[params["fit_model"].isin(models)].copy()
    points = points[(points["year"] == year) & (points["category"] == category)].copy()
    params = params[(params["year"] == year) & (params["category"] == category)].copy()

    regions = sorted(points[region_col].dropna().unique().tolist())
    if not regions:
        raise ValueError("No regions available for plotting after filtering.")

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(output_pdf) as pdf:
        for model in models:
            _plot_summary_page(
                pdf,
                points,
                params,
                model=model,
                year=year,
                category=category,
                route_group=route_group,
                region_col=region_col,
            )

        for region in regions:
            points_region = points[points[region_col] == region]
            params_region = params[params[region_col] == region]
            _plot_region_page(
                pdf,
                region,
                points_region,
                params_region,
                year=year,
                category=category,
                region_col=region_col,
            )

        _plot_equations_page(pdf, route_group)

    return output_pdf


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create Steel-iq original-fit and stretched-fit supply-curve PDF plots by "
        "region, one PDF per mode."
    )
    parser.add_argument("points_file", type=Path, help="Path to points parquet file")
    parser.add_argument("params_file", type=Path, help="Path to params parquet file")
    parser.add_argument("output_dir", type=Path, help="Directory to write one PDF per mode into")
    parser.add_argument(
        "--region-type",
        type=str,
        required=True,
        choices=["REMIND", "ATLAS"],
        help="Region type for plotting",
    )
    args = parser.parse_args()

    points_file = Path(args.points_file)
    params_file = Path(args.params_file)
    if not points_file.exists():
        raise FileNotFoundError(f"Points file not found: {points_file}")
    if not params_file.exists():
        raise FileNotFoundError(f"Params file not found: {params_file}")

    points = pd.read_parquet(points_file)
    params = pd.read_parquet(params_file)

    region_col = "ATLAS_CODE" if args.region_type == "ATLAS" else "remind_region"

    required_points = {
        "mode",
        region_col,
        "year",
        "category",
        "fit_model",
        "price_rank",
        "total_cost_eur_per_t",
        "implied_supply_Mt",
        "steel_iq_cumulative_supply_Mt",
        "q_min_anchor_Mt",
        "q_max_anchor_Mt",
        "q_steel_iq_max_Mt",
        "stretch_factor",
        "p_min_anchor_eur_per_t",
        "p_max_anchor_eur_per_t",
    }
    required_params = {
        "mode",
        region_col,
        "year",
        "category",
        "fit_model",
        "q_min_anchor_Mt",
        "q_max_anchor_Mt",
        "q_steel_iq_max_Mt",
        "stretch_factor",
        "p_min_anchor_eur_per_t",
        "p_max_anchor_eur_per_t",
    }
    missing_points = required_points.difference(points.columns)
    missing_params = required_params.difference(params.columns)
    if missing_points:
        raise KeyError(f"Missing columns in points file: {sorted(missing_points)}")
    if missing_params:
        raise KeyError(f"Missing columns in params file: {sorted(missing_params)}")

    # category and route_group are constant across modes for a single A_11b run; year is not
    # (modes/scenarios may be sourced from different Steel-iq run years), so it's resolved
    # per-mode below.
    category = str(params["category"].iloc[0]) if len(params) > 0 else "P01_crude"
    route_group = str(params["route_group"].iloc[0]) if len(params) > 0 else "unknown"

    modes = sorted(points["mode"].dropna().unique().tolist())
    if not modes:
        raise ValueError("No modes found in points file.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    for mode in modes:
        mode_params = params[params["mode"] == mode]
        if mode_params.empty:
            raise ValueError(f"No params rows found for mode={mode}.")
        year = int(mode_params["year"].iloc[0])
        output_pdf = output_dir / f"{mode}.pdf"
        create_pdf(
            points=points[points["mode"] == mode],
            params=mode_params,
            output_pdf=output_pdf,
            year=year,
            category=category,
            route_group=route_group,
            region_type=args.region_type,
        )
        print(f"Wrote PDF to {output_pdf}")


if __name__ == "__main__":
    main()
