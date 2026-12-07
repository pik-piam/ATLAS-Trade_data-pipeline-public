# ============================================================================
# A_5: Capacity growth utilities (shared by A_5e GEM, A_5c and helper/A_5_OECD)
# ============================================================================
"""
Yearly and rolling 5-year growth rates of regional steelmaking-capacity levels.

All functions work on a long table of capacity levels with the columns
``region, technology, Year, capacity_mt`` and return long tables that carry the same
``region`` / ``technology`` keys.

Definitions
    yearly growth   v_t / v_(t-1) - 1  (a 1-year CAGR); null when the base year is zero/missing.
    rolling 5-year  the window ``first-last`` (label ``01-05`` = 2001-2005) averages the five yearly
                    growth rates of ``first..last`` and therefore spans the capacity change from the
                    year BEFORE ``first`` (the ``base_year``, 2000) to ``last`` (2005).
                    ``avg_yearly_growth`` = arithmetic mean of the five yearly rates;
                    ``cagr_compound`` = the compounded equivalent (v_last / v_base) ** (1/5) - 1.
                    Null when any year of the window starts from a zero or missing level.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

LEVEL_COLS = ["region", "technology", "Year", "capacity_mt"]


def levels_to_wide(levels: pd.DataFrame, technology: str) -> pd.DataFrame:
    """Region x year table for one technology (integer year columns, sorted)."""
    sub = levels[levels["technology"] == technology]
    wide = sub.pivot_table(index="region", columns="Year", values="capacity_mt", aggfunc="sum")
    wide.columns = [int(c) for c in wide.columns]
    return wide.sort_index().sort_index(axis=1)


def yearly_growth(wide: pd.DataFrame) -> pd.DataFrame:
    """Consecutive-year growth per region (columns of ``wide`` are consecutive years)."""
    years = list(wide.columns)
    rows = []
    for region in wide.index:
        for a, b in zip(years[:-1], years[1:]):
            v0, v1, n = wide.loc[region, a], wide.loc[region, b], b - a
            cagr = np.nan if (pd.isna(v0) or pd.isna(v1) or v0 <= 0) else (v1 / v0) ** (1 / n) - 1
            rows.append(
                {
                    "region": region,
                    "start_year": a,
                    "end_year": b,
                    "start_mt": float(v0),
                    "end_mt": float(v1),
                    "cagr": cagr,
                }
            )
    return pd.DataFrame(
        rows, columns=["region", "start_year", "end_year", "start_mt", "end_mt", "cagr"]
    )


def rolling_growth(wide: pd.DataFrame, window: int = 5) -> pd.DataFrame:
    """Rolling ``window``-year average of the yearly growth rates, one window per year."""
    years = list(wide.columns)
    rows = []
    for region in wide.index:
        for i in range(1, len(years) - window + 1):
            base, first, last = years[i - 1], years[i], years[i + window - 1]
            vals = wide.loc[region, years[i - 1 : i + window]].to_numpy(dtype=float)  # base..last
            ok = bool(np.all(np.isfinite(vals)) and np.all(vals[:-1] > 0))
            rates = vals[1:] / vals[:-1] - 1 if ok else None
            rows.append(
                {
                    "region": region,
                    "first_year": first,
                    "last_year": last,
                    "label": f"{str(first)[2:]}-{str(last)[2:]}",
                    "base_year": base,
                    "start_mt": float(vals[0]),
                    "end_mt": float(vals[-1]),
                    "avg_yearly_growth": np.nan if rates is None else float(rates.mean()),
                    "cagr_compound": (
                        np.nan if rates is None else float((vals[-1] / vals[0]) ** (1 / window) - 1)
                    ),
                }
            )
    return pd.DataFrame(
        rows,
        columns=[
            "region",
            "first_year",
            "last_year",
            "label",
            "base_year",
            "start_mt",
            "end_mt",
            "avg_yearly_growth",
            "cagr_compound",
        ],
    )


def growth_tables(levels: pd.DataFrame, window: int = 5) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(yearly, rolling) growth tables over every technology in ``levels``."""
    yearly, rolling = [], []
    for technology in sorted(levels["technology"].unique()):
        wide = levels_to_wide(levels, technology)
        yearly.append(yearly_growth(wide).assign(technology=technology))
        rolling.append(rolling_growth(wide, window).assign(technology=technology))
    return (
        pd.concat(yearly, ignore_index=True)[
            ["region", "technology", "start_year", "end_year", "start_mt", "end_mt", "cagr"]
        ],
        pd.concat(rolling, ignore_index=True)[
            [
                "region",
                "technology",
                "first_year",
                "last_year",
                "label",
                "base_year",
                "start_mt",
                "end_mt",
                "avg_yearly_growth",
                "cagr_compound",
            ]
        ],
    )


def write_parquet(df: pd.DataFrame, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False, compression="snappy", engine="pyarrow")
