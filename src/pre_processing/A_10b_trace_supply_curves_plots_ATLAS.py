"""Create TRACE supply-curve plots by ATLAS region and export to PDF.

This script creates plots for TRACE marginal-cost curves for ATLAS regions.

For each ATLAS region, this script creates one page with three subplots:
- hbi
- steel
- combined (hbi + steel)

Each subplot plots supply_Mt (x-axis) against LCOX_incl_ore (y-axis) -- the same orientation as
the REMIND TRACE plots (fitted with supply_Mt as x, LCOX_incl_ore as y). OLS, exponential, and
sigma fit lines and key statistics are overlaid for hbi and combined only; steel is shown as
reference points without a fit overlay (steel is just an electricity-price-based additional price
floor and isn't independently fitted).

Summary pages are created for each (year, product) combination among {hbi, combined}, with separate plots
for each fit model (OLS, EXP, SIGMA), showing all ATLAS regions on a single plot per year/product/model
combination.

Per-region pages plot each year's TRACE points as a separate line/color (matching the fit overlay colors)
since ATLAS TRACE data now spans multiple years (e.g. 2030, 2050).

This is Stage A_10b_ATLAS of the ATLAS-Trade data pipeline.
"""

from __future__ import annotations

import argparse
import math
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


# --- CONSTANTS ---

PRODUCT_STYLES = {
    "hbi": {"marker": "s", "linestyle": "-", "linewidth": 2.0},
    "steel": {"marker": "^", "linestyle": "--", "linewidth": 1.8},
    "combined": {"marker": "o", "linestyle": "-", "linewidth": 2.0},
}

MODEL_LINESTYLES = {
    "ols": ":",
    "exp": "--",
    "sigma": "-.",
}

# Linestyles for the *selected*-fit summary pages, keyed by A_10a's select_best_trace_fit candidate
# models (log_linear/sigma_anchored/sigma) -- distinct dict from MODEL_LINESTYLES since it's never
# used on the same axes and the candidate set differs (no ols/exp).
SELECTED_MODEL_LINESTYLES = {
    "log_linear": ":",
    "sigma_anchored": "-.",
    "sigma": "--",
}

FIT_PRODUCTS = ["hbi", "combined"]

REGION_GRID_COLS = 3
REGION_GRID_ROWS = 2
REGION_GRID_PAGE_SIZE = REGION_GRID_COLS * REGION_GRID_ROWS  # 6 subplots/page


# --- HELPER FUNCTIONS ---


def _canonical_product(name: str) -> str:
    """Normalize product names for consistent matching."""
    return str(name).strip().lower()


def _padded_limits(
    values: pd.Series | np.ndarray | list[float], pad_frac: float = 0.05
) -> tuple[float, float] | None:
    """Compute padded (min, max) axis limits from real (non-fit) data values.

    Mirrors matplotlib's default ~5% autoscale margin, but is computed explicitly so it can be
    applied after fit-line overlays are drawn, overriding autoscale (which would otherwise also
    stretch to the fit lines' extrapolated range).
    """
    arr = pd.Series(values, dtype="float64")
    arr = arr[np.isfinite(arr)]
    if arr.empty:
        return None

    vmin = float(arr.min())
    vmax = float(arr.max())
    data_range = vmax - vmin
    pad = data_range * pad_frac if data_range > 0 else max(abs(vmax) * pad_frac, 1.0)
    return (vmin - pad, vmax + pad)


def _fit_curve_values_atlas(row: pd.Series, fit_model: str, x_fit: np.ndarray) -> np.ndarray:
    """Calculate fit curve values (LCOX_incl_ore) for a given model, as a function of supply_Mt."""
    if fit_model == "ols":
        return float(row["curve_slope_EUR_p_t_per_Mt"]) * x_fit + float(
            row["curve_intercept_EUR_p_t"]
        )
    if fit_model == "exp":
        return float(row["exp_scale"]) * np.exp(float(row["exp_rate"]) * x_fit)
    if fit_model == "sigma":
        lower = float(row["sigma_lower"])
        delta = float(row["sigma_delta"])
        midpoint = float(row["sigma_midpoint_Mt"])
        steepness = float(row["sigma_steepness"])
        return lower + delta / (1.0 + np.exp(-steepness * (x_fit - midpoint)))
    raise ValueError(f"Unsupported fit model: {fit_model}")


def _format_fit_stats(row: pd.Series, fit_model: str, year: int) -> str:
    """Format fit statistics for plot annotations."""
    if fit_model == "ols":
        return (
            f"{year} OLS\n"
            f"R^2={row['r_squared']:.3f}\n"
            f"slope={row['curve_slope_EUR_p_t_per_Mt']:.4f}\n"
            f"int={row['curve_intercept_EUR_p_t']:.2f}"
        )
    if fit_model == "exp":
        return (
            f"{year} EXP\n"
            f"R^2={row['r_squared']:.3f}\n"
            f"a={row['exp_scale']:.2f}\n"
            f"b={row['exp_rate']:.4f}"
        )
    if fit_model == "sigma":
        upper = (
            row["sigma_lower"] + row["sigma_delta"]
            if pd.notna(row["sigma_lower"]) and pd.notna(row["sigma_delta"])
            else np.nan
        )
        return (
            f"{year} SIGMA\n"
            f"R^2={row['r_squared']:.3f}\n"
            f"l={row['sigma_lower']:.2f}\n"
            f"u={upper:.2f}\n"
            f"m={row['sigma_midpoint_Mt']:.2f}\n"
            f"k={row['sigma_steepness']:.3f}"
        )
    return f"{year} {fit_model.upper()}"


def _fit_curve_values_selected(row: pd.Series, x_fit: np.ndarray) -> np.ndarray:
    """Calculate the *selected*-fit curve values, dispatching on row['selected_fit_model'].

    Mirrors the anchored fit constructions in A_10a_trace_supply_curves.py: log_linear and
    sigma_anchored pass exactly through the curve's lowest-supply anchor point (x0, y0); sigma is the
    original unconstrained sigmoid (a selection candidate, but not anchored).
    """
    model = row["selected_fit_model"]
    if model == "log_linear":
        x0 = float(row["min_supply_Mt"])
        y0 = float(row["anchor_cost_EUR_p_t"])
        a = float(row["loglin_a_EUR_p_t"])
        b = float(row["loglin_b_EUR_p_t_per_Mt"])
        return y0 + a * np.log(x_fit / x0) + b * (x_fit - x0)
    if model == "sigma_anchored":
        x0 = float(row["min_supply_Mt"])
        y0 = float(row["anchor_cost_EUR_p_t"])
        delta = float(row["sigma_anchored_delta_EUR_p_t"])
        k = float(row["sigma_anchored_steepness"])
        m = float(row["sigma_anchored_midpoint_Mt"])
        sig = lambda x: 1.0 / (1.0 + np.exp(-k * (x - m)))  # noqa: E731
        return y0 + delta * (sig(x_fit) - sig(x0))
    if model == "sigma":
        lower = float(row["sigma_lower"])
        delta = float(row["sigma_delta"])
        midpoint = float(row["sigma_midpoint_Mt"])
        steepness = float(row["sigma_steepness"])
        return lower + delta / (1.0 + np.exp(-steepness * (x_fit - midpoint)))
    raise ValueError(f"Unsupported selected fit model: {model}")


def _plot_product_curve(
    ax: plt.Axes, df_region: pd.DataFrame, product: str, year_colors: dict[int, str]
) -> tuple[float, float, float, float] | None:
    """Plot product curve points, one line per year so multi-year TRACE data (e.g. 2030, 2050) isn't merged.

    Returns the (x_min, x_max, y_min, y_max) bounds of the actually-plotted TRACE points (not any
    fit-line overlay drawn later), or None if nothing was plotted for this panel.
    """
    product_df = df_region[df_region["product_canonical"] == product]
    if product_df.empty:
        return None

    style = PRODUCT_STYLES.get(product, {"marker": "o", "linestyle": "-", "linewidth": 1.8})
    has_year = "year" in product_df.columns

    x_values: list[pd.Series] = []
    y_values: list[pd.Series] = []

    for year in sorted(product_df["year"].dropna().unique()) if has_year else [None]:
        curve = product_df if year is None else product_df[product_df["year"] == year]
        curve = curve.sort_values("supply_Mt")
        if curve.empty:
            continue

        color = (
            year_colors.get(int(year), "#2A6FBB")
            if year is not None
            else next(iter(year_colors.values()), "#2A6FBB")
        )
        label = f"{product} ({int(year)})" if year is not None else product
        ax.plot(
            curve["supply_Mt"],
            curve["LCOX_incl_ore"],
            color=color,
            marker=style["marker"],
            linestyle=style["linestyle"],
            linewidth=style["linewidth"],
            markersize=4,
            alpha=0.95,
            label=label,
        )
        x_values.append(curve["supply_Mt"])
        y_values.append(curve["LCOX_incl_ore"])

    if not x_values:
        return None

    x_all = pd.concat(x_values)
    y_all = pd.concat(y_values)
    return (float(x_all.min()), float(x_all.max()), float(y_all.min()), float(y_all.max()))


def _overlay_fits_atlas(
    ax: plt.Axes,
    fit_region: pd.DataFrame,
    product: str,
    models: list[str],
    year_colors: dict[int, str],
) -> None:
    """Overlay fit lines on the plot for a given product, across whatever years are present."""
    stats_lines: list[tuple[str, str]] = []

    for year in sorted(fit_region["year"].dropna().unique()):
        year_rows = fit_region[
            (fit_region["product_canonical"] == product) & (fit_region["year"] == year)
        ]
        if year_rows.empty:
            continue

        color = year_colors.get(int(year), "#444444")
        for model in models:
            row = year_rows[year_rows["fit_model"] == model]
            if row.empty:
                continue

            r = row.iloc[0]
            if pd.isna(r["min_supply_Mt"]) or pd.isna(r["max_supply_Mt"]):
                continue

            x_fit = np.linspace(float(r["min_supply_Mt"]), float(r["max_supply_Mt"]), 200)
            y_fit = _fit_curve_values_atlas(r, model, x_fit)
            ax.plot(
                x_fit,
                y_fit,
                color=color,
                linestyle=MODEL_LINESTYLES.get(model, "--"),
                linewidth=2.0,
                alpha=0.95,
                label=f"{int(year)} {model.upper()}",
            )

            stats_lines.append(("\n".join([_format_fit_stats(r, model, int(year))]), color))

    y_pos = 0.98
    for text, color in stats_lines:
        ax.text(
            1.02,
            y_pos,
            text,
            transform=ax.transAxes,
            va="top",
            ha="left",
            color=color,
            fontsize=8,
        )
        y_pos -= 0.19


def _plot_region_page(
    pdf: PdfPages,
    region: str,
    df_region: pd.DataFrame,
    fit_region: pd.DataFrame,
    year_colors: dict[int, str],
) -> None:
    """Plot a single page for an ATLAS region with three subplots."""
    fig, axes = plt.subplots(1, 3, figsize=(18, 5.8))
    fig.suptitle(f"TRACE Supply Curves - ATLAS Region: {region}", fontsize=14)

    panels = [
        ("hbi", True),
        ("steel", False),
        ("combined", True),
    ]

    for ax, (product, with_fits) in zip(axes, panels):
        bounds = _plot_product_curve(ax, df_region, product, year_colors)

        if with_fits:
            _overlay_fits_atlas(ax, fit_region, product, ["ols", "exp", "sigma"], year_colors)

        if bounds is not None:
            x_min, x_max, y_min, y_max = bounds
            x_limits = _padded_limits([x_min, x_max])
            y_limits = _padded_limits([y_min, y_max])
            if x_limits is not None:
                ax.set_xlim(*x_limits)
            if y_limits is not None:
                ax.set_ylim(*y_limits)

        ax.set_title(product)
        ax.set_xlabel("Supply [million tons]")
        ax.set_ylabel("LCOS [EUR/t]")
        ax.grid(alpha=0.25)
        ax.legend(loc="best", fontsize=8)

    fig.subplots_adjust(right=0.84, wspace=0.38, top=0.84)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def _plot_summary_page(
    pdf: PdfPages,
    df: pd.DataFrame,
    fits: pd.DataFrame,
    year: int,
    product: str,
    model: str,
) -> None:
    """Plot all ATLAS regions for one year/product on a single summary page.

    For each region, plots TRACE data points and overlays the fit line for the specified model.
    """
    fig, ax = plt.subplots(1, 1, figsize=(12.5, 8))

    subset = df[(df["product_canonical"] == product) & (df["year"] == year)].copy()
    fits_subset = fits[
        (fits["year"] == year)
        & (fits["product_canonical"] == product)
        & (fits["fit_model"] == model)
    ].copy()

    regions = sorted(subset["region_atlas"].dropna().unique().tolist())
    if not regions:
        plt.close(fig)
        return

    cmap = plt.get_cmap("tab20", max(len(regions), 1))
    style = PRODUCT_STYLES.get(product, {"marker": "o", "linestyle": "-", "linewidth": 1.8})

    for idx, region in enumerate(regions):
        color = cmap(idx)
        curve = subset[subset["region_atlas"] == region].sort_values("supply_Mt")
        if curve.empty:
            continue

        ax.plot(
            curve["supply_Mt"],
            curve["LCOX_incl_ore"],
            color=color,
            marker=style["marker"],
            linestyle=style["linestyle"],
            linewidth=2.8 if region == "EUR" else 1.4,
            markersize=3.2,
            alpha=0.65,
            label=region,
        )

    for idx, region in enumerate(regions):
        color = cmap(idx)
        region_fits = fits_subset[fits_subset["region_atlas"] == region]

        if region_fits.empty:
            continue

        r = region_fits.iloc[0]
        if pd.isna(r["min_supply_Mt"]) or pd.isna(r["max_supply_Mt"]):
            continue

        x_fit = np.linspace(float(r["min_supply_Mt"]), float(r["max_supply_Mt"]), 160)
        y_fit = _fit_curve_values_atlas(r, model, x_fit)

        label = f"{model.upper()}" if idx == 0 else None
        ax.plot(
            x_fit,
            y_fit,
            color=color,
            linestyle=MODEL_LINESTYLES.get(model, "--"),
            linewidth=3.0 if region == "EUR" else 1.5,
            alpha=0.95,
            label=label,
        )

    ax.set_title(f"Summary {year} - {product.upper()} ({model.upper()}) (all ATLAS regions)")
    ax.set_xlabel("Supply [million tons]")
    ax.set_ylabel("LCOS [EUR/t]")

    # Fit x/y axis limits to the actual TRACE data points (``subset``), not the fit-line overlays
    # plotted above -- see REMIND script for rationale.
    x_limits = _padded_limits(subset["supply_Mt"])
    y_limits = _padded_limits(subset["LCOX_incl_ore"])
    if x_limits is not None:
        ax.set_xlim(*x_limits)
    if y_limits is not None:
        ax.set_ylim(*y_limits)

    ax.grid(alpha=0.25)
    ax.legend(loc="upper left", fontsize=7, ncol=2, frameon=True)

    linestyle_desc = MODEL_LINESTYLES.get(model, "-")
    fig.text(
        0.99,
        0.01,
        f"Solid lines: TRACE data | {model.upper()} fit: {linestyle_desc}",
        ha="right",
        va="bottom",
        fontsize=8,
    )

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def _plot_selected_fit_summary_page(
    pdf: PdfPages,
    df: pd.DataFrame,
    selected_fits: pd.DataFrame,
    year: int,
    product: str,
) -> None:
    """Plot all ATLAS regions' TRACE data with their *selected* fit curve only, for one year/product.

    Unlike `_plot_summary_page` (one fixed model applied to every region), each region here uses
    whichever model A_10a's `select_best_trace_fit` picked for that region/product/year (best of
    log_linear/sigma_anchored/sigma by R^2) -- so the overlaid line's model can vary region to region.
    The legend labels each distinct selected model once (by linestyle), and per-region colors match
    the data points as usual.
    """
    fig, ax = plt.subplots(1, 1, figsize=(12.5, 8))

    subset = df[(df["product_canonical"] == product) & (df["year"] == year)].copy()
    fits_subset = selected_fits[
        (selected_fits["product_canonical"] == product) & (selected_fits["year"] == year)
    ].copy()

    regions = sorted(subset["region_atlas"].dropna().unique().tolist())
    if not regions:
        plt.close(fig)
        return

    cmap = plt.get_cmap("tab20", max(len(regions), 1))
    style = PRODUCT_STYLES.get(product, {"marker": "o", "linestyle": "-", "linewidth": 1.8})

    # First, plot TRACE data points for all regions.
    for idx, region in enumerate(regions):
        color = cmap(idx)
        curve = subset[subset["region_atlas"] == region].sort_values("supply_Mt")
        if curve.empty:
            continue

        ax.plot(
            curve["supply_Mt"],
            curve["LCOX_incl_ore"],
            color=color,
            marker=style["marker"],
            linestyle=style["linestyle"],
            linewidth=2.8 if region == "EUR" else 1.4,
            markersize=3.2,
            alpha=0.65,
            label=region,
        )

    # Then, overlay each region's selected fit curve, labeling each distinct model once.
    labeled_models: set[str] = set()
    for idx, region in enumerate(regions):
        color = cmap(idx)
        region_fit = fits_subset[fits_subset["region_atlas"] == region]
        if region_fit.empty:
            continue

        r = region_fit.iloc[0]
        if pd.isna(r["min_supply_Mt"]) or pd.isna(r["max_supply_Mt"]):
            continue

        model = r["selected_fit_model"]
        x_fit = np.linspace(float(r["min_supply_Mt"]), float(r["max_supply_Mt"]), 160)
        y_fit = _fit_curve_values_selected(r, x_fit)

        label = None
        if model not in labeled_models:
            label = f"selected: {model.upper()}"
            labeled_models.add(model)

        ax.plot(
            x_fit,
            y_fit,
            color=color,
            linestyle=SELECTED_MODEL_LINESTYLES.get(model, "-"),
            linewidth=3.0 if region == "EUR" else 1.5,
            alpha=0.95,
            label=label,
        )

    ax.set_title(f"Summary {year} - {product.upper()} (SELECTED FIT) (all ATLAS regions)")
    ax.set_xlabel("Supply [million tons]")
    ax.set_ylabel("LCOS [EUR/t]")

    x_limits = _padded_limits(subset["supply_Mt"])
    y_limits = _padded_limits(subset["LCOX_incl_ore"])
    if x_limits is not None:
        ax.set_xlim(*x_limits)
    if y_limits is not None:
        ax.set_ylim(*y_limits)

    ax.grid(alpha=0.25)
    ax.legend(loc="upper left", fontsize=7, ncol=2, frameon=True)

    fig.text(
        0.99,
        0.01,
        "Solid lines: TRACE data | selected fit per region: best of "
        "log_linear/sigma_anchored/sigma by R^2 (line style shows which)",
        ha="right",
        va="bottom",
        fontsize=8,
    )

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def _plot_summary_data_page(
    pdf: PdfPages,
    df: pd.DataFrame,
    year: int,
    product: str,
) -> None:
    """Plot all ATLAS regions' raw TRACE data points for one year/product -- no fit overlay.

    Data-only sibling of `_plot_summary_page`: same per-region tab20 coloring and EUR-linewidth
    emphasis on the data line, but with the fit-overlay loop and fit-describing footnote removed.
    """
    fig, ax = plt.subplots(1, 1, figsize=(12.5, 8))

    subset = df[(df["year"] == year) & (df["product_canonical"] == product)].copy()

    regions = sorted(subset["region_atlas"].dropna().unique().tolist())
    if not regions:
        plt.close(fig)
        return

    cmap = plt.get_cmap("tab20", max(len(regions), 1))
    style = PRODUCT_STYLES.get(product, {"marker": "o", "linestyle": "-", "linewidth": 1.8})

    for idx, region in enumerate(regions):
        color = cmap(idx)
        curve = subset[subset["region_atlas"] == region].sort_values("supply_Mt")
        if curve.empty:
            continue

        ax.plot(
            curve["supply_Mt"],
            curve["LCOX_incl_ore"],
            color=color,
            marker=style["marker"],
            linestyle=style["linestyle"],
            linewidth=2.8 if region == "EUR" else 1.4,
            markersize=3.2,
            alpha=0.65,
            label=region,
        )

    ax.set_title(f"Data {year} - {product.upper()} (all ATLAS regions)")
    ax.set_xlabel("Supply [million tons]")
    ax.set_ylabel("LCOS [EUR/t]")

    x_limits = _padded_limits(subset["supply_Mt"])
    y_limits = _padded_limits(subset["LCOX_incl_ore"])
    if x_limits is not None:
        ax.set_xlim(*x_limits)
    if y_limits is not None:
        ax.set_ylim(*y_limits)

    ax.grid(alpha=0.25)
    ax.legend(loc="upper left", fontsize=7, ncol=2, frameon=True)

    fig.text(
        0.99,
        0.01,
        "Raw TRACE data points only -- no OLS/EXP/SIGMA fit overlay.",
        ha="right",
        va="bottom",
        fontsize=8,
    )

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def _plot_region_grid_pages(
    pdf: PdfPages,
    regions: list[str],
    df: pd.DataFrame,
    year_colors: dict[int, str],
    product: str,
) -> None:
    """Plot paginated 3x2 small-multiples grid pages, one subplot per ATLAS region.

    Each subplot shows a single region's TRACE data points for one `product` (no fit overlay),
    colored by year via `year_colors`. Called once per product (hbi, combined) so each gets its
    own separate set of paginated grid pages.
    """
    total = len(regions)
    if total == 0:
        return

    page_count = math.ceil(total / REGION_GRID_PAGE_SIZE)

    for page_idx in range(page_count):
        start = page_idx * REGION_GRID_PAGE_SIZE
        end = min(start + REGION_GRID_PAGE_SIZE, total)
        page_regions = regions[start:end]

        fig, axes = plt.subplots(REGION_GRID_ROWS, REGION_GRID_COLS, figsize=(16, 9))
        fig.suptitle(
            f"TRACE Data (no fits) - ATLAS {product.upper()} - Regions {start + 1}-{end} of {total}",
            fontsize=14,
        )
        flat_axes = axes.flatten()

        for ax, region in zip(flat_axes, page_regions):
            df_region = df[df["region_atlas"] == region]

            bounds = _plot_product_curve(ax, df_region, product, year_colors)

            if bounds is not None:
                x_limits = _padded_limits([bounds[0], bounds[1]])
                y_limits = _padded_limits([bounds[2], bounds[3]])
                if x_limits is not None:
                    ax.set_xlim(*x_limits)
                if y_limits is not None:
                    ax.set_ylim(*y_limits)

            ax.set_title(region)
            ax.set_xlabel("Supply [million tons]")
            ax.set_ylabel("LCOS [EUR/t]")
            ax.grid(alpha=0.25)
            if bounds is not None:
                ax.legend(loc="best", fontsize=7)

        for ax in flat_axes[len(page_regions) :]:
            fig.delaxes(ax)

        fig.subplots_adjust(wspace=0.35, hspace=0.45, top=0.90)
        pdf.savefig(fig, bbox_inches="tight")
        plt.close(fig)


def _plot_equations_page(pdf: PdfPages) -> None:
    """Plot equations page with fitting equations."""
    fig, ax = plt.subplots(1, 1, figsize=(12.5, 8))
    ax.axis("off")

    title = "Fitting Equations Used (ATLAS TRACE Plots)"
    intro = (
        "The curves overlaid in hbi and combined subplots are fitted on ATLAS TRACE points "
        "(supply_Mt [Mt] as x, LCOX_incl_ore [EUR/t] as y) -- the same axis orientation as the "
        "REMIND TRACE fits."
    )

    eq_ols = "OLS fit\nlcox(supply) = slope * supply + intercept"
    eq_exp = "Exponential fit\nlcox(supply) = a * exp(b * supply)"
    eq_sigma = "Sigma fit\nlcox(supply) = l + (u - l) / (1 + exp(-k * (supply - m)))"
    r2_text = "Goodness of fit in annotation boxes: R^2 = 1 - SS_res / SS_tot."

    selected_title = "Selected fit (separate summary pages, hbi/combined only)"
    selected_intro = (
        "Per region/product/year, A_10a picks the best of the three candidates below by R^2 "
        "(select_best_trace_fit). log_linear/sigma_anchored are anchored to pass exactly through "
        "(x0, y0), the curve's lowest-supply point."
    )
    eq_loglin = "log_linear\nlcox(supply) = y0 + a*ln(supply/x0) + b*(supply-x0)"
    eq_sigma_anchored = "sigma_anchored\nlcox(supply) = y0 + delta*(sig(supply)-sig(x0)), sig(x)=1/(1+exp(-k*(x-m)))"

    ax.text(0.03, 0.94, title, fontsize=18, fontweight="bold", va="top", ha="left")
    ax.text(0.03, 0.88, intro, fontsize=11, va="top", ha="left")
    ax.text(0.03, 0.74, eq_ols, fontsize=11, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.62, eq_exp, fontsize=11, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.50, eq_sigma, fontsize=11, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.36, selected_title, fontsize=13, fontweight="bold", va="top", ha="left")
    ax.text(0.03, 0.31, selected_intro, fontsize=9.5, va="top", ha="left")
    ax.text(0.03, 0.20, eq_loglin, fontsize=10, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.11, eq_sigma_anchored, fontsize=10, va="top", ha="left", family="monospace")
    ax.text(0.03, 0.02, r2_text, fontsize=9, va="bottom", ha="left")

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def create_atlas_trace_supply_curve_pdf(
    aggregated_file: Path,
    fit_file: Path,
    selected_fit_file: Path,
    output_pdf: Path,
) -> Path:
    """Create PDF with TRACE supply curve plots for ATLAS regions."""
    aggregated_file = Path(aggregated_file)
    fit_file = Path(fit_file)
    selected_fit_file = Path(selected_fit_file)
    output_pdf = Path(output_pdf)

    if not aggregated_file.exists():
        raise FileNotFoundError(f"Aggregated input parquet not found: {aggregated_file}")
    if not fit_file.exists():
        raise FileNotFoundError(f"Fit summary parquet not found: {fit_file}")
    if not selected_fit_file.exists():
        raise FileNotFoundError(f"Selected fit parquet not found: {selected_fit_file}")

    df = pd.read_parquet(aggregated_file).copy()
    fits = pd.read_parquet(fit_file).copy()
    selected_fits = pd.read_parquet(selected_fit_file).copy()

    required_df_cols = {"region_atlas", "supply_Mt", "product", "LCOX_incl_ore", "year"}
    required_fit_cols = {
        "region_atlas",
        "product",
        "year",
        "min_supply_Mt",
        "max_supply_Mt",
        "r_squared",
        "fit_model",
    }
    required_selected_fit_cols = {
        "region_atlas",
        "product",
        "year",
        "selected_fit_model",
        "r_squared",
        "min_supply_Mt",
        "max_supply_Mt",
        "anchor_cost_EUR_p_t",
    }

    missing_df = required_df_cols.difference(df.columns)
    missing_fit = required_fit_cols.difference(fits.columns)
    missing_selected_fit = required_selected_fit_cols.difference(selected_fits.columns)
    if missing_df:
        raise KeyError(f"Missing columns in aggregated parquet: {sorted(missing_df)}")
    if missing_fit:
        raise KeyError(f"Missing columns in fit parquet: {sorted(missing_fit)}")
    if missing_selected_fit:
        raise KeyError(f"Missing columns in selected fit parquet: {sorted(missing_selected_fit)}")

    df["product_canonical"] = df["product"].map(_canonical_product)
    fits["product_canonical"] = fits["product"].map(_canonical_product)
    selected_fits["product_canonical"] = selected_fits["product"].map(_canonical_product)

    df = df[df["product_canonical"].isin(["hbi", "steel", "combined"])].copy()
    fits = fits[fits["product_canonical"].isin(FIT_PRODUCTS)].copy()
    selected_fits = selected_fits[selected_fits["product_canonical"].isin(FIT_PRODUCTS)].copy()

    regions = sorted(df["region_atlas"].dropna().unique().tolist())
    if not regions:
        raise ValueError("No ATLAS regions found in aggregated parquet after filtering.")

    years = sorted(int(y) for y in fits["year"].dropna().unique().tolist())
    years_data = sorted(int(y) for y in df["year"].dropna().unique().tolist())
    cmap = plt.get_cmap("tab10", max(len(years), 1))
    year_colors = {year: cmap(idx) for idx, year in enumerate(years)}

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(output_pdf) as pdf:
        # Data-only pages (real TRACE points, no fit overlay) -- front of the PDF.
        for year in years_data:
            for product in FIT_PRODUCTS:
                _plot_summary_data_page(pdf, df, year, product)

        for product in FIT_PRODUCTS:
            _plot_region_grid_pages(pdf, regions, df, year_colors, product)

        # Summary pages: one per (year, product in {hbi, combined}, fit model)
        models = ["ols", "exp", "sigma"]
        for year in years:
            for product in FIT_PRODUCTS:
                for model in models:
                    _plot_summary_page(pdf, df, fits, year, product, model)

        # Summary pages: selected-fit only (best of log_linear/sigma_anchored/sigma by R^2, from
        # A_10a's select_best_trace_fit) -- one per (year, product in {hbi, combined}).
        years_selected = sorted(int(y) for y in selected_fits["year"].dropna().unique().tolist())
        for year in years_selected:
            for product in FIT_PRODUCTS:
                _plot_selected_fit_summary_page(pdf, df, selected_fits, year, product)

        for region in regions:
            df_region = df[df["region_atlas"] == region]
            fit_region = fits[fits["region_atlas"] == region]
            _plot_region_page(pdf, region, df_region, fit_region, year_colors)

        _plot_equations_page(pdf)

    return output_pdf


def main() -> None:
    """Main entry point for creating ATLAS TRACE supply curve PDF plots."""
    parser = argparse.ArgumentParser(
        description="Create TRACE supply-curve PDF plots by ATLAS region."
    )
    parser.add_argument(
        "aggregated_file", type=Path, help="Path to ATLAS-aggregated TRACE parquet."
    )
    parser.add_argument("fit_file", type=Path, help="Path to combined fit summary parquet.")
    parser.add_argument(
        "selected_fit_file",
        type=Path,
        help="Path to selected-fit parquet (one row per curve, best of log_linear/sigma_anchored/sigma).",
    )
    parser.add_argument("output_pdf", type=Path, help="Path to output PDF file.")
    args = parser.parse_args()

    result_pdf = create_atlas_trace_supply_curve_pdf(
        aggregated_file=args.aggregated_file,
        fit_file=args.fit_file,
        selected_fit_file=args.selected_fit_file,
        output_pdf=args.output_pdf,
    )

    print(f"Wrote PDF to {result_pdf}")


if __name__ == "__main__":
    main()
