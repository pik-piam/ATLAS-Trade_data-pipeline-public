# ============================================================================
# A_5c: Historical Income-Group Capacity-CAGR Bounds
# ============================================================================
"""
Empirical min/max growth bounds per World Bank income group, from historical steelmaking-CAPACITY
growth by REMIND-12 region.

For every REMIND region and every rolling 5-year window (A_5e GEM: window ``first-last`` averages
the yearly growth of ``first..last`` and starts from the capacity of ``base_year`` = ``first - 1``),
the window's growth rate is joined to the region's income band at the window's base year, from
REMIND's own GDP-per-capita trajectory (f_gdp.cs3r x st_population.cs4r, interpolated to annual
resolution). Per (source, technology, income band) the minimum and maximum growth over the kept
windows are the bounds.

Which bounds are used: A_5d caps REMIND's future series with the bounds of the configured
``capacity_source`` (GEM) and, per series, the matching technology (BOF, EAF_IF, combined).

Other capacity sources: the pipeline only feeds GEM. ``build_income_cagr_bounds`` accepts further
rolling-growth tables via ``extra_rolling_files`` ({source label: path}); they get their own rows in
both outputs, flagged ``used_for_cap = False`` unless ``capacity_source`` names them. The OECD crude
steelmaking capacity series (combined technology only) is processed outside the pipeline in
``helper/A_5_OECD/`` (formerly a pipeline stage), whose runner can rebuild these tables with OECD added for
comparison. Because OECD has no BOF / EAF_IF split, it cannot replace GEM as ``capacity_source``.

Rules (config ``income_cagr_cap.historical``)
    * windows must lie within start_year (first base year) .. end_year (last window end year), so
      with start_year 2000 the first window is 01-05 (capacity 2000 -> 2005) and no window uses a
      year before 2000;
    * only windows ending at/after ``min_window_end_year`` set the bounds;
    * positive growth above ``exclude_cagr_above`` (small-base outliers) is excluded, negative
      growth is never excluded;
    * ``trim_extremes`` windows are then dropped at EACH end per (source, technology, band) before
      taking min/max, so a single small region or event cannot set a bound. Rolling windows
      overlap, so the dropped windows can belong to the same event; a band with too few windows
      (<= 2 x trim_extremes) is treated as empty and takes the fallback band's bounds;
    * a band without any observation for a technology (currently "Low income": no REMIND region, a
      continent-scale aggregate, has ever averaged that poor) takes the bounds of ``fallback_band``.

Outputs
    A_5c_capacity_cagr_history.parquet   one row per (source, technology, region, window), with the
        income band, outlier flag and whether the window sets the bounds (``in_bounds_window``);
    A_5c_income_cagr_bounds.parquet      one row per (source, technology, income band): n / min / max
        of the kept windows plus the effective (fallback-substituted) bounds.
"""

import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5_capacity_growth_utils import write_parquet
from src.pre_processing.A_5_income_cagr_utils import (
    DEFAULT_THRESHOLDS,
    INCOME_BAND_ORDER,
    classify_income_band,
    compute_gdp_per_capita,
    get_income_cap_config,
    interpolate_gdp_per_capita_annual,
    read_remind_gdp_total,
    read_remind_population,
)

# --- PATH SETUP END ---

HISTORY_COLS = [
    "source",
    "technology",
    "remind_region",
    "first_year",
    "last_year",
    "base_year",
    "start_mt",
    "end_mt",
    "avg_yearly_growth",
    "cagr_compound",
    "cagr",
    "gdp_per_capita_base_usd",
    "income_band",
    "excluded_outlier",
    "exclusion_reason",
    "in_bounds_window",
]
BOUNDS_COLS = [
    "source",
    "technology",
    "income_band",
    "n",
    "n_trimmed_each_end",
    "untrimmed_min_cagr",
    "untrimmed_max_cagr",
    "min_cagr",
    "max_cagr",
    "effective_min_cagr",
    "effective_max_cagr",
    "bounds_source",
    "used_for_cap",
]


def compute_capacity_cagr_history(
    rolling_by_source: dict[str, pd.DataFrame],
    gdp_pc_annual: pd.Series,
    cagr_column: str = "avg_yearly_growth",
    start_year: int = 1990,
    end_year: int = 2025,
    min_window_end_year: int = 1991,
    exclude_cagr_above: float = 0.20,
    thresholds: Optional[dict] = None,
) -> pd.DataFrame:
    """Rolling-window capacity growth per (source, technology, region), with income band per window.

    ``rolling_by_source`` maps a source label (e.g. "GEM") to its rolling growth table (A_5e layout).
    ``gdp_pc_annual`` is a (Region, Year) GDP-per-capita series (annual resolution).
    """
    frames = []
    for source, rolling in rolling_by_source.items():
        frame = rolling.rename(columns={"region": "remind_region"}).copy()
        frame["source"] = source
        frames.append(frame)
    history = pd.concat(frames, ignore_index=True)
    history = history[
        (history["base_year"] >= start_year) & (history["last_year"] <= end_year)
    ].copy()

    history["cagr"] = history[cagr_column]
    keys = list(zip(history["remind_region"], history["base_year"]))
    history["gdp_per_capita_base_usd"] = gdp_pc_annual.reindex(keys).to_numpy(dtype=float)
    band = classify_income_band(
        history["gdp_per_capita_base_usd"], thresholds or DEFAULT_THRESHOLDS
    )
    history["income_band"] = band.where(history["gdp_per_capita_base_usd"].notna(), None)
    history["excluded_outlier"] = history["cagr"] > exclude_cagr_above
    history["exclusion_reason"] = np.where(
        history["excluded_outlier"], f"cagr > {exclude_cagr_above:.0%}", ""
    )
    history["in_bounds_window"] = history["last_year"] >= min_window_end_year
    return history.sort_values(
        ["source", "technology", "remind_region", "base_year"], ignore_index=True
    )[HISTORY_COLS]


def _band_stats(kept: pd.DataFrame, trim_extremes: int) -> pd.DataFrame:
    """n, untrimmed and trimmed min/max per income band (all four bands, in band order).

    A band is ``usable`` when it has more than 2 x trim_extremes windows (and at least one);
    otherwise its trimmed bounds stay NaN and the caller substitutes the fallback band.
    """
    rows = {}
    for band in INCOME_BAND_ORDER:
        values = np.sort(kept.loc[kept["income_band"] == band, "cagr"].to_numpy(dtype=float))
        n = len(values)
        usable = n > 0 and n > 2 * trim_extremes
        rows[band] = {
            "n": n,
            "usable": usable,
            "untrimmed_min": values[0] if n else np.nan,
            "untrimmed_max": values[-1] if n else np.nan,
            "min_cagr": values[trim_extremes] if usable else np.nan,
            "max_cagr": values[n - 1 - trim_extremes] if usable else np.nan,
        }
    return pd.DataFrame.from_dict(rows, orient="index")


def compute_income_cagr_bounds(
    history: pd.DataFrame,
    capacity_source: str = "GEM",
    fallback_band: str = "Lower-middle income",
    trim_extremes: int = 0,
) -> pd.DataFrame:
    """Per (source, technology, band) n / min / max over the kept windows, with fallback bounds.

    ``trim_extremes`` drops that many of the lowest and of the highest windows before taking
    min/max (``min_cagr`` / ``max_cagr`` are the trimmed values, ``untrimmed_*`` the raw extremes).
    ``n`` counts the kept windows before trimming.
    """
    kept = history[
        history["cagr"].notna()
        & ~history["excluded_outlier"]
        & history["income_band"].notna()
        & history["in_bounds_window"]
    ]
    rows = []
    for (source, technology), group in history.groupby(["source", "technology"]):
        stats = _band_stats(
            kept[(kept["source"] == source) & (kept["technology"] == technology)], trim_extremes
        )
        if stats.loc[fallback_band, "n"] == 0:
            raise ValueError(
                f"Fallback band '{fallback_band}' has no observations for {source}/{technology} "
                "-- cannot substitute it for an empty band."
            )
        if not stats.loc[fallback_band, "usable"]:
            raise ValueError(
                f"Fallback band '{fallback_band}' has too few windows ({stats.loc[fallback_band, 'n']}) "
                f"for {source}/{technology} to trim {trim_extremes} at each end."
            )
        fb_min, fb_max = stats.loc[fallback_band, ["min_cagr", "max_cagr"]]
        for band in INCOME_BAND_ORDER:
            n = stats.loc[band, "n"]
            own = stats.loc[band, "usable"]
            rows.append(
                {
                    "source": source,
                    "technology": technology,
                    "income_band": band,
                    "n": int(n),
                    "n_trimmed_each_end": trim_extremes if own else 0,
                    "untrimmed_min_cagr": stats.loc[band, "untrimmed_min"],
                    "untrimmed_max_cagr": stats.loc[band, "untrimmed_max"],
                    "min_cagr": stats.loc[band, "min_cagr"],
                    "max_cagr": stats.loc[band, "max_cagr"],
                    "effective_min_cagr": stats.loc[band, "min_cagr"] if own else fb_min,
                    "effective_max_cagr": stats.loc[band, "max_cagr"] if own else fb_max,
                    "bounds_source": band if own else fallback_band,
                    "used_for_cap": source.lower() == capacity_source.lower(),
                }
            )
    return pd.DataFrame(rows, columns=BOUNDS_COLS)


def build_income_cagr_bounds(
    gem_rolling_file: str,
    gdp_file: str,
    population_file: str,
    history_output_file: str,
    bounds_output_file: str,
    config_overrides: Optional[dict] = None,
    verbose: bool = True,
    extra_rolling_files: Optional[dict[str, str]] = None,
) -> Optional[str]:
    """Compute and save both A_5c outputs. Returns the bounds output path, None on failure.

    ``extra_rolling_files`` ({source label: rolling growth parquet}) adds comparison sources next
    to GEM, e.g. {"OECD": ...} from helper/A_5_OECD/; the pipeline itself passes none.
    """
    try:
        cfg = get_income_cap_config(config_overrides)
        hist_cfg = cfg["historical"]
        thresholds = cfg.get("thresholds_usd_per_capita") or DEFAULT_THRESHOLDS
        capacity_source = str(cfg.get("capacity_source", "gem")).upper()
        rolling_files = {"GEM": gem_rolling_file, **(extra_rolling_files or {})}
        if verbose:
            print(">>> A_5c: historical income-group capacity-CAGR bounds")
            for source, path in rolling_files.items():
                print(f"    {source} rolling growth: {path}")
            print(f"    Capacity source for the caps: {capacity_source}")

        gdp_pc = interpolate_gdp_per_capita_annual(
            compute_gdp_per_capita(
                read_remind_gdp_total(gdp_file),
                read_remind_population(population_file),
                cfg.get("gdp_ssp_scenario", "SSP2"),
            )
        )
        history = compute_capacity_cagr_history(
            {source: pd.read_parquet(path) for source, path in rolling_files.items()},
            gdp_pc,
            cagr_column=hist_cfg.get("cagr_column", "avg_yearly_growth"),
            start_year=int(hist_cfg.get("start_year", 1990)),
            end_year=int(hist_cfg.get("end_year", 2025)),
            min_window_end_year=int(hist_cfg.get("min_window_end_year", 1991)),
            exclude_cagr_above=float(hist_cfg.get("exclude_cagr_above", 0.20)),
            thresholds=thresholds,
        )
        bounds = compute_income_cagr_bounds(
            history,
            capacity_source=capacity_source,
            fallback_band=cfg.get("fallback_band", "Lower-middle income"),
            trim_extremes=int(hist_cfg.get("trim_extremes", 0)),
        )

        if verbose:
            print(f"    History rows: {len(history):,}")
            print(f"    Excluded as outliers: {int(history['excluded_outlier'].sum())}")
            shown = bounds[bounds["used_for_cap"]].drop(columns=["used_for_cap", "bounds_source"])
            print(shown.round(4).to_string(index=False))

        write_parquet(history, history_output_file)
        write_parquet(bounds, bounds_output_file)
        if verbose:
            print(f"    Saved: {history_output_file}")
            print(f"    Saved: {bounds_output_file}")
        return str(bounds_output_file)
    except Exception as e:
        if verbose:
            print(f"    Error building income CAGR bounds: {e}")
            import traceback

            traceback.print_exc()
        return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Compute income-group capacity-CAGR bounds from GEM rolling growth"
    )
    parser.add_argument("--gem-rolling-file", type=str, required=True)
    parser.add_argument("--gdp-file", type=str, required=True)
    parser.add_argument("--population-file", type=str, required=True)
    parser.add_argument("--history-output-file", type=str, required=True)
    parser.add_argument("--bounds-output-file", type=str, required=True)
    args = parser.parse_args()

    build_income_cagr_bounds(
        gem_rolling_file=args.gem_rolling_file,
        gdp_file=args.gdp_file,
        population_file=args.population_file,
        history_output_file=args.history_output_file,
        bounds_output_file=args.bounds_output_file,
        verbose=True,
    )
