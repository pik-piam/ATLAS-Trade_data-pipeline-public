"""
Script: run_a5d_remind_income_capped_trajectory.py (A_5d - REMIND income-capped trajectory)

Purpose:
    Cap REMIND's future non-DRI, BF-BOF and Scrap-EAF trajectories (A_5b REMIND) against the
    historical income-group capacity-growth bounds from A_5c (GEM combined / BOF / EAF+IF),
    producing a schema-identical drop-in replacement for A_5b_REMIND's model_inputs output.

Usage:
    pixi run python scripts/run_a5d_remind_income_capped_trajectory.py \
        <remind_file> <bounds_file> <gdp_file> <population_file> \
        <output_file> <output_file_ext> <trace_output_file> \
        [<available_scrap_file> <scrap_cap_trace_output_file>]

Arguments:
    remind_file: Path to A_5b_REMIND_regional_dri_share_and_steel_demand.parquet
    bounds_file: Path to A_5c_income_cagr_bounds.parquet (per source / technology / income band)
    gdp_file: Path to REMIND_MR_DRIVERS/f_gdp.cs3r
    population_file: Path to REMIND_MR_DRIVERS/st_population.cs4r
    output_file: Path to output the capped trajectory parquet
    output_file_ext: Path to external copy (e.g., ../ATLAS-Trade-public/data/model_inputs/)
    trace_output_file: Path to output the per-period capping diagnostic trace parquet
    available_scrap_file: (optional) A_6d REMIND available-scrap parquet; caps SCRAP_EAF after the
        income caps (config income_cagr_cap.scrap_availability_cap)
    scrap_cap_trace_output_file: (optional) Path to output the scrap-availability cap trace parquet
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5d_REMIND_income_capped_trajectory import (
    compute_income_capped_trajectory,
)

# --- PATH SETUP END ---


def main():
    """Entry point for A_5d REMIND rule."""
    if len(sys.argv) not in (8, 10):
        print(
            "Usage: python run_a5d_remind_income_capped_trajectory.py <remind_file> "
            "<bounds_file> <gdp_file> <population_file> <output_file> "
            "<output_file_ext> <trace_output_file> "
            "[<available_scrap_file> <scrap_cap_trace_output_file>]"
        )
        sys.exit(1)

    (
        remind_file,
        bounds_file,
        gdp_file,
        population_file,
        output_file,
        output_file_ext,
        trace_output_file,
    ) = sys.argv[1:8]
    available_scrap_file, scrap_cap_trace_output_file = (sys.argv[8:10] + [None, None])[:2]

    result = compute_income_capped_trajectory(
        remind_file=remind_file,
        bounds_file=bounds_file,
        gdp_file=gdp_file,
        population_file=population_file,
        output_file=output_file,
        output_file_ext=output_file_ext,
        trace_output_file=trace_output_file,
        available_scrap_file=available_scrap_file,
        scrap_cap_trace_output_file=scrap_cap_trace_output_file,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Built REMIND income-capped trajectory")
        print(f"    Output: {result}")
        sys.exit(0)
    else:
        print("\n>>> FAILED: Could not build REMIND income-capped trajectory")
        sys.exit(1)


if __name__ == "__main__":
    main()
