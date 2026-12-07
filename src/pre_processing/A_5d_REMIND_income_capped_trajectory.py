# ============================================================================
# A_5d: REMIND Income-Capped Trajectories (non-DRI, BF-BOF and Scrap-EAF steel demand)
# ============================================================================
"""
Cap the 5-year CAGR of three REMIND series against the historical income-group capacity-growth
bounds from A_5c, so A_11d's supply-curve stretching (2030-2050) isn't driven by growth/decline
rates far more extreme than anything ever observed for a region at that income level.

Series and their Steel-iq route groups (config ``income_cagr_cap.series_to_technology``)
    non_dri_steel_demand_mt  combined         GEM combined capacity bounds
    BF_BOF                   fossil_unabated  GEM BOF capacity bounds
    SCRAP_EAF                scrap_eaf        GEM EAF + induction furnace capacity bounds
with ``non_dri_steel_demand_mt = raw_steel_demand_mt - DRI_H2_EAF - DRI_NG_EAF - DRI_NG_EAF_CCS``
(= BF_BOF + BF_BOF_CCS + SCRAP_EAF, computed in A_5b). The Total and the DRI routes are never capped:
the bounds come from an era with essentially no H2/NG-DRI, so they are a valid yardstick for the
non-DRI routes but not for REMIND's deliberate green DRI ramp-up.

Algorithm, per (scenario, remind_region, series), years 2025 -> 2030 -> ... -> 2050:
    remind[y]    = the series in A_5b
    capped[2025] = remind[2025]                       (shared anchor)

    for each period (start_y -> end_y):
        remind_cagr = (remind[end_y] / remind[start_y]) ** (1/n) - 1
        band = income_band(gdp_per_capita[region, start_y])  # dynamic, REMIND's own GDP path
        cap_min, cap_max = bounds[series' technology].effective_[min|max]_cagr[band]
        effective_cagr = clip(remind_cagr, cap_min, cap_max)
        capped[end_y] = capped[start_y] * (1 + effective_cagr) ** n

Each period is clipped independently, using REMIND's own CAGR for THAT period only -- no
cross-period memory (an earlier version stayed pinned to a cap until the capped level "caught up" to
REMIND's; that was wrong: when REMIND's own trend reverses, a stale cap compounds an unwarranted
divergence). Both directions are capped, so REMIND's phase-outs are limited to the historical
capacity-decline bound of the income group.

Zero levels
    * REMIND level <= 0 at the period start while the capped path is still positive (REMIND has
      phased the route out, the capped path has not): the raw CAGR is taken as -100% (level stays 0)
      or +inf (restart from 0) and clipped like any other, so the capped path keeps declining/growing
      at the bound instead of jumping to REMIND's zero.
    * both REMIND and the capped level are 0, or a level is negative (invalid): the raw value passes
      through for that period.

Scrap-availability cap (after the income caps, config ``income_cagr_cap.scrap_availability_cap``)
    SCRAP_EAF[scenario, region, y] = min(income-capped SCRAP_EAF, available_scrap[region, y])
    for the projection years y >= ``from_year`` (config default 2025, i.e. including the 2025 anchor
    A_11d rebases its baseline curve on; 2030 would keep that anchor REMIND-raw). available_scrap
    is A_6d's REMIND-MFA ``value_mt`` (scrap_pool__steel_production_scrap_based,
    Mt; incl. forming / manufacturing scrap), the same for every REMIND scenario. Only SCRAP_EAF changes;
    non_dri_steel_demand_mt is left at its own (combined) cap, since fossil routes can replace the
    missing scrap-based steel. A missing region/year in the scrap file is an error, not a skip.

Everything else is left exactly as REMIND projected it: raw_steel_demand_mt (the Total), BF_BOF_CCS,
the DRI columns, the Total_* aggregates and the share columns are byte-identical to A_5b, so within
the output file the shares no longer match the three capped tonnages. Only the three series change,
and only for 2025-2050 of the real REMIND regions ("World" and other years pass through raw). The
output schema is A_5b's, a structural drop-in replacement.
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

from src.pre_processing.A_5_income_cagr_utils import (
    DEFAULT_THRESHOLDS,
    classify_income_band,
    compute_gdp_per_capita,
    get_income_cap_config,
    read_remind_gdp_total,
    read_remind_population,
)

# --- PATH SETUP END ---

DEFAULT_PROJECTION_YEARS = (2025, 2030, 2035, 2040, 2045, 2050)

DEFAULT_SERIES_TO_TECHNOLOGY = {
    "non_dri_steel_demand_mt": "combined",
    "BF_BOF": "BOF",
    "SCRAP_EAF": "EAF_IF",
}

FINAL_COLS = [
    "scenario",
    "Year",
    "remind_region",
    "raw_steel_demand_mt",
    "BF_BOF",
    "BF_BOF_CCS",
    "DRI_H2_EAF",
    "DRI_NG_EAF",
    "DRI_NG_EAF_CCS",
    "SCRAP_EAF",
    "Total_DRI_Steel",
    "Total_BF_BOF_Steel",
    "DRI_Share",
    "SCRAP_Share",
    "BF_BOF_Share",
    "DRI_plus_BF_BOF_Share",
    "non_dri_steel_demand_mt",
]


def _cap_one_series(
    years: list[int],
    remind_levels: dict[int, float],
    gdp_per_capita: dict[int, float],
    bounds: pd.DataFrame,
    thresholds: dict,
) -> tuple[dict[int, float], list[dict]]:
    """Cap one (scenario, region, series) across the projection years. Each period's REMIND CAGR is
    clipped independently against that period's income-band bounds -- no state carried across
    periods. ``bounds`` is indexed by income band. Returns (capped_level dict, trace rows)."""
    capped_level = {years[0]: remind_levels[years[0]]}
    trace_rows = []

    for i in range(1, len(years)):
        start_y, end_y = years[i - 1], years[i]
        n = end_y - start_y
        r0, r1 = remind_levels[start_y], remind_levels[end_y]
        c0 = capped_level[start_y]

        gdp_pc = gdp_per_capita[start_y]
        band = classify_income_band(pd.Series([gdp_pc]), thresholds).iloc[0]
        cap_min = float(bounds.loc[band, "effective_min_cagr"])
        cap_max = float(bounds.loc[band, "effective_max_cagr"])

        if r0 < 0 or r1 < 0:
            remind_cagr = float("nan")  # invalid (negative) level: pass raw through
        elif r0 > 0:
            remind_cagr = (r1 / r0) ** (1.0 / n) - 1.0
        elif c0 > 0:
            remind_cagr = -1.0 if r1 == 0 else float("inf")  # route is 0 in REMIND, not yet capped
        else:
            remind_cagr = float("nan")  # both zero: nothing to cap

        if np.isnan(remind_cagr):
            effective_cagr = float("nan")
            capped_level[end_y] = r1
            was_clipped = False
        else:
            effective_cagr = float(np.clip(remind_cagr, cap_min, cap_max))
            capped_level[end_y] = c0 * (1.0 + effective_cagr) ** n
            was_clipped = not np.isclose(effective_cagr, remind_cagr, rtol=1e-9, atol=1e-12)

        trace_rows.append(
            {
                "period_start_year": start_y,
                "period_end_year": end_y,
                "remind_level_start_mt": r0,
                "remind_level_end_mt": r1,
                "capped_level_start_mt": c0,
                "capped_level_end_mt": capped_level[end_y],
                "remind_cagr": remind_cagr,
                "gdp_per_capita_start_usd": gdp_pc,
                "income_band": band,
                "cap_min": cap_min,
                "cap_max": cap_max,
                "effective_cagr": effective_cagr,
                "was_clipped": was_clipped,
            }
        )
    return capped_level, trace_rows


def apply_scrap_availability_cap(
    combined: pd.DataFrame,
    available_scrap: pd.DataFrame,
    years: list[int],
    value_col: str = "value_mt",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Cap SCRAP_EAF at the REMIND-MFA available scrap per (region, year), for every scenario.

    ``available_scrap`` is A_6d's REMIND table (Time, region, ``value_col`` [Mt]). Only real
    regions (not "World") and the given ``years`` are capped. Returns (capped frame, trace) with one
    trace row per (scenario, region, year) that was checked.
    """
    avail = available_scrap.set_index(["region", "Time"])[value_col]
    out = combined.copy()
    mask = out["Year"].isin(years) & (out["remind_region"] != "World")
    needed = set(zip(out.loc[mask, "remind_region"], out.loc[mask, "Year"]))
    missing = sorted(needed - set(avail.index))
    if missing:
        raise ValueError(f"No available-scrap value for (region, year) {missing[:10]}")

    keys = list(zip(out.loc[mask, "remind_region"], out.loc[mask, "Year"]))
    cap = np.array([avail[k] for k in keys], dtype=float)
    before = out.loc[mask, "SCRAP_EAF"].to_numpy(dtype=float)
    after = np.minimum(before, cap)
    out.loc[mask, "SCRAP_EAF"] = after

    trace = out.loc[mask, ["scenario", "remind_region", "Year"]].assign(
        scrap_eaf_income_capped_mt=before,
        available_scrap_mt=cap,
        scrap_eaf_final_mt=after,
        was_capped=before > cap,
    )
    return out, trace.reset_index(drop=True)


def _load_bounds_by_technology(bounds_file: str) -> dict[str, pd.DataFrame]:
    """technology -> bounds indexed by income band, for the rows flagged ``used_for_cap``."""
    bounds = pd.read_parquet(bounds_file)
    if "used_for_cap" in bounds.columns:
        bounds = bounds[bounds["used_for_cap"]]
    return {
        technology: group.set_index("income_band")
        for technology, group in bounds.groupby("technology")
    }


def compute_income_capped_trajectory(
    remind_file: str,
    bounds_file: str,
    gdp_file: str,
    population_file: str,
    output_file: str,
    output_file_ext: Optional[str] = None,
    trace_output_file: Optional[str] = None,
    ssp_scenario: Optional[str] = None,
    projection_years=DEFAULT_PROJECTION_YEARS,
    thresholds: Optional[dict] = None,
    series_to_technology: Optional[dict] = None,
    available_scrap_file: Optional[str] = None,
    scrap_cap_trace_output_file: Optional[str] = None,
    scrap_cap_from_year: Optional[int] = None,
    verbose: bool = True,
) -> Optional[str]:
    """Income-group CAGR caps (all three series), then, if ``available_scrap_file`` is given and
    ``income_cagr_cap.scrap_availability_cap.enabled`` is not false, the scrap-availability cap
    on SCRAP_EAF (see module docstring)."""
    try:
        remind_file = Path(remind_file)
        if not remind_file.exists():
            if verbose:
                print(f"    Error: REMIND file not found: {remind_file}")
            return None

        cfg = get_income_cap_config()
        series_to_technology = (
            series_to_technology or cfg.get("series_to_technology") or DEFAULT_SERIES_TO_TECHNOLOGY
        )
        ssp_scenario = ssp_scenario or cfg.get("gdp_ssp_scenario", "SSP2")
        thresholds = thresholds or cfg.get("thresholds_usd_per_capita") or DEFAULT_THRESHOLDS

        if verbose:
            print(">>> A_5d: REMIND income-capped trajectories")
            print(f"    REMIND file: {remind_file}")
            print(f"    Bounds file: {bounds_file}")
            print(f"    Series -> technology: {series_to_technology}")

        remind = pd.read_parquet(remind_file)
        missing_cols = [c for c in series_to_technology if c not in remind.columns]
        if missing_cols:
            raise ValueError(
                f"{missing_cols} not found in {remind_file.name} -- re-run A_5b "
                f"(a_5b_remind_regional_aggregation) so it adds them."
            )
        bounds_by_tech = _load_bounds_by_technology(bounds_file)
        missing_tech = sorted(set(series_to_technology.values()) - set(bounds_by_tech))
        if missing_tech:
            raise ValueError(f"No capacity bounds for technologies {missing_tech} in {bounds_file}")

        gdp_pc = compute_gdp_per_capita(
            read_remind_gdp_total(gdp_file), read_remind_population(population_file), ssp_scenario
        )
        projection_years = list(projection_years)

        overrides: dict[tuple, float] = {}
        trace_rows_all: list[dict] = []

        for (scenario, region), grp in remind.groupby(["scenario", "remind_region"]):
            if region == "World":
                continue
            grp = grp.set_index("Year")

            missing_years = [y for y in projection_years if y not in grp.index]
            if missing_years:
                if verbose:
                    print(
                        f"    Warning: {scenario}/{region} missing projection year(s) "
                        f"{missing_years}; no capping applied"
                    )
                continue

            gdp_pc_series = {}
            for y in projection_years:
                try:
                    gdp_pc_series[y] = float(gdp_pc.loc[(region, y)])
                except KeyError:
                    gdp_pc_series[y] = np.nan
            nan_years = [y for y, v in gdp_pc_series.items() if np.isnan(v)]
            if nan_years:
                raise ValueError(f"No GDP-per-capita data for region={region} years={nan_years}")

            for series, technology in series_to_technology.items():
                remind_levels = {y: float(grp.loc[y, series]) for y in projection_years}
                capped_level, trace_rows = _cap_one_series(
                    projection_years,
                    remind_levels,
                    gdp_pc_series,
                    bounds_by_tech[technology],
                    thresholds,
                )
                for tr in trace_rows:
                    trace_rows_all.append(
                        {
                            "scenario": scenario,
                            "remind_region": region,
                            "series": series,
                            "technology": technology,
                            **tr,
                        }
                    )
                for y in projection_years:
                    overrides[(series, scenario, region, y)] = capped_level[y]

        combined = remind.copy()
        keys = list(zip(combined["scenario"], combined["remind_region"], combined["Year"]))
        for series in series_to_technology:
            combined[series] = [
                overrides.get((series, *k), v) for k, v in zip(keys, combined[series])
            ]

        scrap_trace = None
        scrap_cfg = cfg.get("scrap_availability_cap") or {}
        if available_scrap_file and scrap_cfg.get("enabled", True):
            from_year = scrap_cap_from_year or scrap_cfg.get("from_year", 2025)
            cap_years = [y for y in projection_years if y >= from_year]
            combined, scrap_trace = apply_scrap_availability_cap(
                combined,
                pd.read_parquet(available_scrap_file),
                cap_years,
                value_col=scrap_cfg.get("column", "value_mt"),
            )
            if verbose:
                capped = scrap_trace[scrap_trace["was_capped"]]
                print(
                    f"    SCRAP_EAF scrap-availability cap ({available_scrap_file}, years {cap_years}): "
                    f"capped {len(capped)} of {len(scrap_trace)} (scenario, region, year) observations, "
                    f"removed {(capped['scrap_eaf_income_capped_mt'] - capped['scrap_eaf_final_mt']).sum():,.1f} Mt "
                    "summed over them"
                )

        combined = combined[FINAL_COLS]
        combined = combined.sort_values(["Year", "scenario", "remind_region"]).reset_index(
            drop=True
        )

        if verbose:
            trace_df = pd.DataFrame(trace_rows_all)
            print(f"    Output rows: {len(combined):,}")
            for series, group in trace_df.groupby("series"):
                print(
                    f"    {series}: capped {int(group['was_clipped'].sum())} of {len(group)} "
                    "(scenario, region, period) observations"
                )

        output_file = Path(output_file)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        combined.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
        if verbose:
            print(f"    Saved: {output_file}")

        if output_file_ext:
            output_file_ext = Path(output_file_ext)
            output_file_ext.parent.mkdir(parents=True, exist_ok=True)
            combined.to_parquet(
                output_file_ext, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved external copy: {output_file_ext}")

        if trace_output_file:
            trace_output_file = Path(trace_output_file)
            trace_output_file.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame(trace_rows_all).to_parquet(
                trace_output_file, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved capping trace: {trace_output_file}")

        if scrap_cap_trace_output_file and scrap_trace is not None:
            scrap_cap_trace_output_file = Path(scrap_cap_trace_output_file)
            scrap_cap_trace_output_file.parent.mkdir(parents=True, exist_ok=True)
            scrap_trace.to_parquet(
                scrap_cap_trace_output_file, index=False, compression="snappy", engine="pyarrow"
            )
            if verbose:
                print(f"    Saved scrap-availability cap trace: {scrap_cap_trace_output_file}")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error building income-capped trajectory: {e}")
            import traceback

            traceback.print_exc()
        return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Cap REMIND's non-DRI, BF-BOF and Scrap-EAF trajectories by income-group bounds"
    )
    parser.add_argument("--remind-file", type=str, required=True)
    parser.add_argument("--bounds-file", type=str, required=True)
    parser.add_argument("--gdp-file", type=str, required=True)
    parser.add_argument("--population-file", type=str, required=True)
    parser.add_argument("--output-file", type=str, required=True)
    parser.add_argument("--output-file-ext", type=str, default=None)
    parser.add_argument("--trace-output-file", type=str, default=None)
    parser.add_argument("--available-scrap-file", type=str, default=None)
    parser.add_argument("--scrap-cap-trace-output-file", type=str, default=None)
    args = parser.parse_args()

    compute_income_capped_trajectory(
        remind_file=args.remind_file,
        bounds_file=args.bounds_file,
        gdp_file=args.gdp_file,
        population_file=args.population_file,
        output_file=args.output_file,
        output_file_ext=args.output_file_ext,
        trace_output_file=args.trace_output_file,
        available_scrap_file=args.available_scrap_file,
        scrap_cap_trace_output_file=args.scrap_cap_trace_output_file,
        verbose=True,
    )
