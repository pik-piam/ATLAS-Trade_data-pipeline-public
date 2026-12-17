# ============================================================================
# A_5: Income-group CAGR utilities (shared by A_5c and A_5d)
# ============================================================================
"""
Shared readers/helpers for classifying REMIND regions into World Bank income
groups from their GDP-per-capita trajectory, used by both
A_5c_historical_income_cagr_bounds.py (historical empirical bounds) and
A_5d_REMIND_income_capped_trajectory.py (future capped trajectory).

GDP is read from `f_gdp.cs3r` (total GDP, mil. constant 2017 Int$PPP, native
5-year grid) rather than `st_gdppc.cs4r`/`ce_gdppc.cs4r` (GDP per capita, a
different price basis: 2005 USD$PPP) -- the income-band thresholds below were
derived against the f_gdp series, so both the historical and future sides of
this pipeline must keep using it for consistency.

Income thresholds are World Bank FY2027 GNI-per-capita classification bands
(Atlas method, current USD), applied here as fixed real cutoffs against our
constant-2017 Int$PPP series -- an orientation, not an exact WB reclassification
(the currency methodology differs), held fixed across the whole time range since
the series is already in constant prices.
"""

from __future__ import annotations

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

# --- PATH SETUP END ---


INCOME_BAND_ORDER = ["Low income", "Lower-middle income", "Upper-middle income", "High income"]

DEFAULT_THRESHOLDS = {
    "low_max": 1175,
    "lower_middle_max": 4635,
    "upper_middle_max": 14375,
}


def read_remind_gdp_total(gdp_file: str) -> pd.DataFrame:
    """Parse f_gdp.cs3r into long format: Year, Region, ssp_scenario, gdp_mn
    (million constant 2017 Int$PPP). Comment lines start with '*'; the header
    row itself is 'dummy,dummy,SSP1,SSP2,...' -- the first two columns are
    renamed to Year/Region, the rest melted into one scenario column."""
    df = pd.read_csv(gdp_file, comment="*", header=0)
    df.columns = ["Year", "Region"] + list(df.columns[2:])
    ssp_cols = [c for c in df.columns if c not in ("Year", "Region")]
    return df.melt(
        id_vars=["Year", "Region"],
        value_vars=ssp_cols,
        var_name="ssp_scenario",
        value_name="gdp_mn",
    )


def read_remind_population(population_file: str) -> pd.DataFrame:
    """Parse st_population.cs4r: comment lines start with '*', no header row,
    columns are Year, Region, ssp_scenario, population (inhabitants)."""
    return pd.read_csv(
        population_file,
        comment="*",
        header=None,
        names=["Year", "Region", "ssp_scenario", "population"],
    )


def compute_gdp_per_capita(
    gdp_df: pd.DataFrame, pop_df: pd.DataFrame, ssp_scenario: str = "SSP2"
) -> pd.Series:
    """GDP per capita (Int$PPP, constant 2017 prices) indexed by (Region, Year),
    for one SSP scenario."""
    gdp = gdp_df[gdp_df["ssp_scenario"] == ssp_scenario]
    pop = pop_df[pop_df["ssp_scenario"] == ssp_scenario]
    merged = gdp.merge(pop, on=["Year", "Region"], suffixes=("_gdp", "_pop"))
    merged["gdp_per_capita"] = merged["gdp_mn"] * 1e6 / merged["population"]
    return merged.set_index(["Region", "Year"])["gdp_per_capita"]


def interpolate_gdp_per_capita_annual(gdp_per_capita: pd.Series) -> pd.Series:
    """Fill the years between the native grid points of a (Region, Year) GDP-per-capita series.

    f_gdp.cs3r is on a 5-year grid; rolling windows need an income band for every base year. Values
    are interpolated linearly in log space (constant growth between grid points). Years outside the
    grid's range are not extrapolated.
    """
    wide = gdp_per_capita.unstack("Year").sort_index(axis=1)
    years = list(range(int(wide.columns.min()), int(wide.columns.max()) + 1))
    log_wide = np.log(wide.astype(float)).reindex(columns=years)
    filled = np.exp(log_wide.interpolate(axis=1, method="linear", limit_area="inside"))
    out = filled.stack()
    out.index = out.index.set_names(["Region", "Year"])
    out.name = "gdp_per_capita"
    return out


def get_income_cap_config(overrides: Optional[dict] = None) -> dict:
    """``income_cagr_cap`` block of config.yaml with ``overrides`` (a nested dict) merged on top."""
    from src import utils

    cfg = dict(utils.get_config().get("income_cagr_cap", {}))
    cfg["historical"] = dict(cfg.get("historical", {}))
    cfg["series_to_technology"] = dict(cfg.get("series_to_technology", {}))
    for key, value in (overrides or {}).items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key] = {**cfg[key], **value}
        else:
            cfg[key] = value
    return cfg


def classify_income_band(gdp_per_capita: pd.Series, thresholds: Optional[dict] = None) -> pd.Series:
    """World Bank income band per value, closed-lower/open-upper:
    <=low_max -> Low income, <=lower_middle_max -> Lower-middle income,
    <=upper_middle_max -> Upper-middle income, else High income."""
    t = thresholds or DEFAULT_THRESHOLDS
    conditions = [
        gdp_per_capita <= t["low_max"],
        gdp_per_capita <= t["lower_middle_max"],
        gdp_per_capita <= t["upper_middle_max"],
    ]
    choices = INCOME_BAND_ORDER[:3]
    return pd.Series(
        np.select(conditions, choices, default=INCOME_BAND_ORDER[3]),
        index=gdp_per_capita.index,
        name="income_band",
    )
