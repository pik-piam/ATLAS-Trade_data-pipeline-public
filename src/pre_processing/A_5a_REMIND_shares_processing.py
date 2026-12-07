# ============================================================================
# A_5a: REMIND Steel Shares Processing
# ============================================================================
"""
Process REMIND MIF scenario files to extract steel production shares.

This module processes individual REMIND scenario MIF files, calculates
DRI, SCRAP, and BF-BOF shares, and outputs comprehensive steel data.
"""

import sys
import os
from pathlib import Path
from typing import Optional, List
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))


# --- PATH SETUP END ---


def process_remind_scenario(
    mif_file: str,
    scenario: str,
    output_file: str,
    numerator_variables: Optional[List[str]] = None,
    denominator_variable: Optional[str] = None,
    verbose: bool = True,
) -> Optional[str]:
    """
    Process a single REMIND MIF scenario file to extract steel production shares.

    Args:
        mif_file: Path to input MIF CSV file
        scenario: Scenario name (e.g., "NPi2025")
        output_file: Path to output parquet file
        numerator_variables: List of variable names for numerator calculations
        denominator_variable: Variable name for denominator
        verbose: Print progress messages

    Returns:
        Path to output file if successful, None otherwise
    """
    mif_file = Path(mif_file)
    output_file = Path(output_file)

    if not mif_file.exists():
        if verbose:
            print(f"Error: MIF file not found: {mif_file}")
        return None

    # Default variables if not provided
    if numerator_variables is None:
        numerator_variables = [
            "Production|Industry|Steel|+|BF-BOF",
            "Production|Industry|Steel|+|BF-BOF-CCS",
            "Production|Industry|Steel|+|DRI-H2-EAF",
            "Production|Industry|Steel|+|DRI-NG-EAF",
            "Production|Industry|Steel|+|DRI-NG-EAF-CCS",
            "Production|Industry|Steel|+|SCRAP-EAF",
        ]

    if denominator_variable is None:
        denominator_variable = "Production|Industry|Steel"

    if verbose:
        print(f">>> Processing REMIND scenario: {scenario}")
        print(f"    Input: {mif_file.name}")
        print(f"    Output: {output_file}")

    try:
        # Read MIF file (CSV with semicolon delimiter)
        if verbose:
            print("    Reading MIF file...")
        df = pd.read_csv(mif_file, delimiter=";")

        # Remove any unnamed columns (trailing semicolon issue)
        df = df.loc[:, ~df.columns.str.startswith("Unnamed")]

        # Remove Model and Scenario columns if present
        df = df.drop(columns=["Model", "Scenario"], errors="ignore")

        # Filter to only the variables we need
        target_variables = numerator_variables + [denominator_variable]
        df = df[df["Variable"].isin(target_variables)].copy()

        # Get year columns (numeric column names)
        year_columns = [col for col in df.columns if str(col).isdigit()]

        # Melt to long format
        if verbose:
            print("    Melting to long format...")
        long_df = df.melt(
            id_vars=["Region", "Variable", "Unit"],
            value_vars=year_columns,
            var_name="Year",
            value_name="Value",
        )
        long_df["Value"] = pd.to_numeric(long_df["Value"], errors="coerce")

        # Pivot to wide format for easier calculations
        if verbose:
            print("    Pivoting to wide format...")
        wide_df = long_df.pivot_table(
            index=["Region", "Year"], columns="Variable", values="Value", aggfunc="sum"
        ).reset_index()

        # Rename columns for clarity
        column_mapping = {
            "Production|Industry|Steel|+|DRI-H2-EAF": "DRI_H2_EAF",
            "Production|Industry|Steel|+|DRI-NG-EAF": "DRI_NG_EAF",
            "Production|Industry|Steel|+|DRI-NG-EAF-CCS": "DRI_NG_EAF_CCS",
            "Production|Industry|Steel|+|BF-BOF": "BF_BOF",
            "Production|Industry|Steel|+|BF-BOF-CCS": "BF_BOF_CCS",
            "Production|Industry|Steel|+|SCRAP-EAF": "SCRAP_EAF",
            "Production|Industry|Steel": "Total_Steel",
        }
        wide_df = wide_df.rename(columns=column_mapping)

        # Calculate derived variables
        if verbose:
            print("    Calculating shares...")

        # Total DRI Steel
        wide_df["Total_DRI_Steel"] = (
            wide_df["DRI_H2_EAF"].fillna(0)
            + wide_df["DRI_NG_EAF"].fillna(0)
            + wide_df["DRI_NG_EAF_CCS"].fillna(0)
        )

        # Total BF-BOF Steel
        wide_df["Total_BF_BOF_Steel"] = wide_df["BF_BOF"].fillna(0) + wide_df["BF_BOF_CCS"].fillna(
            0
        )

        # DRI Share
        wide_df["DRI_Share"] = wide_df["Total_DRI_Steel"] / wide_df["Total_Steel"]

        # SCRAP Share
        wide_df["SCRAP_Share"] = wide_df["SCRAP_EAF"].fillna(0) / wide_df["Total_Steel"]

        # BF-BOF Share
        wide_df["BF_BOF_Share"] = wide_df["Total_BF_BOF_Steel"] / wide_df["Total_Steel"]

        # Ensure output directory exists
        output_file.parent.mkdir(parents=True, exist_ok=True)

        # Save as parquet
        if verbose:
            print("    Saving to parquet...")
        wide_df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(
                f"    Rows: {len(wide_df):,}, File size: {os.path.getsize(output_file) / 1024**2:.1f} MB"
            )

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error processing {scenario}: {e}")
            import traceback

            traceback.print_exc()
        return None


def process_all_remind_scenarios(
    input_dir: str,
    output_dir: str,
    scenarios: List[str],
    numerator_variables: Optional[List[str]] = None,
    denominator_variable: Optional[str] = None,
    verbose: bool = True,
) -> dict:
    """
    Process all REMIND scenarios.

    Args:
        input_dir: Directory containing MIF files
        output_dir: Directory for output parquet files
        scenarios: List of scenario names to process
        numerator_variables: List of variable names for numerator calculations
        denominator_variable: Variable name for denominator
        verbose: Print progress messages

    Returns:
        Dictionary mapping scenario names to output file paths
    """
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results = {}
    for scenario in scenarios:
        mif_file = input_dir / f"REMIND_generic_SSP2-{scenario}-AMT.mif"
        output_file = output_dir / f"A_5a_steel_data_{scenario}.parquet"

        result = process_remind_scenario(
            mif_file=str(mif_file),
            scenario=scenario,
            output_file=str(output_file),
            numerator_variables=numerator_variables,
            denominator_variable=denominator_variable,
            verbose=verbose,
        )

        if result:
            results[scenario] = result
        else:
            if verbose:
                print(f"    Warning: Failed to process scenario {scenario}")

    return results


if __name__ == "__main__":
    # For standalone testing
    import argparse

    parser = argparse.ArgumentParser(description="Process REMIND MIF scenario files")
    parser.add_argument(
        "--input-dir",
        type=str,
        default="data/raw_data/REMIND_steel_demands",
        help="Input directory containing MIF files",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="data/processed_data/A_5a_REMIND_steel_data",
        help="Output directory for parquet files",
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=["NPi2025", "PkBudg650", "PkBudg750", "PkBudg1000"],
        help="Scenarios to process",
    )
    args = parser.parse_args()

    process_all_remind_scenarios(
        input_dir=args.input_dir, output_dir=args.output_dir, scenarios=args.scenarios, verbose=True
    )
