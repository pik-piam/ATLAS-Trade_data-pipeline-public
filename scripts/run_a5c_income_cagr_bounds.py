"""
Script: run_a5c_income_cagr_bounds.py (A_5c - historical income-group capacity-CAGR bounds)

Purpose:
    Join the rolling 5-year GEM steelmaking-capacity growth of each REMIND-12 region (combined,
    BOF, EAF_IF) to a World Bank income band via REMIND's own GDP-per-capita trajectory at each
    window's base year, and derive per-(source, technology, band) empirical min/max bounds used
    downstream by A_5d to cap REMIND's future trajectories. (OECD capacity for comparison:
    helper/A_5_OECD/run_oecd_capacity.py.)

Usage:
    pixi run python scripts/run_a5c_income_cagr_bounds.py <gem_rolling_file> <gdp_file> \
        <population_file> <history_output_file> <bounds_output_file>

Arguments:
    gem_rolling_file: A_5e_GEM_steel_capacity_rolling5y_growth_REMIND.parquet
    gdp_file: Path to REMIND_MR_DRIVERS/f_gdp.cs3r
    population_file: Path to REMIND_MR_DRIVERS/st_population.cs4r
    history_output_file: Path to output the per-(source, technology, region, window) parquet
    bounds_output_file: Path to output the per-(source, technology, income band) bounds parquet
"""

import sys
from pathlib import Path

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_5c_historical_income_cagr_bounds import build_income_cagr_bounds

# --- PATH SETUP END ---


def main():
    """Entry point for A_5c rule."""
    if len(sys.argv) != 6:
        print(
            "Usage: python run_a5c_income_cagr_bounds.py <gem_rolling_file> <gdp_file> "
            "<population_file> <history_output_file> <bounds_output_file>"
        )
        sys.exit(1)

    (
        gem_rolling_file,
        gdp_file,
        population_file,
        history_output_file,
        bounds_output_file,
    ) = sys.argv[1:6]

    result = build_income_cagr_bounds(
        gem_rolling_file=gem_rolling_file,
        gdp_file=gdp_file,
        population_file=population_file,
        history_output_file=history_output_file,
        bounds_output_file=bounds_output_file,
        verbose=True,
    )

    if result:
        print("\n>>> SUCCESS: Built historical income-group capacity-CAGR bounds")
        print(f"    Output: {result}")
        sys.exit(0)
    print("\n>>> FAILED: Could not build income-group capacity-CAGR bounds")
    sys.exit(1)


if __name__ == "__main__":
    main()
