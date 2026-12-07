# ============================================================================
# A_4c / A_6c: Plastics remind-mfa ingest
# ============================================================================
"""
Ingest the two remind-mfa plastics outputs into model-input parquets.

Both CSVs live in <ATLAS_RAW_DATA>/REMIND_plastics and are already at
REMIND-H12 region resolution (no ISO3 mapping or regional aggregation needed):

  - primary_market__fabrication.csv (A_6c, plastics fabrication demand):
      Time, Element, Region, Material, value [t]
  - production_by_region_year.csv   (A_4c, plastics production):
      Time, Region, Material, value [t]

Processing is identical for both: drop the excluded materials (textile fibres,
so the mass scope matches the traded `primary_plastics` composite good), sum
the remaining Material (and Element) mass per (Time, Region), and save as
parquet. Output schemas mirror the existing steel model inputs so the model can
consume them without new readers:

  - A_6c fabrication demand -> Time, region, value_mt        (like A_6b, Mt)
  - A_4c production         -> Year, region, category, quantity (like A_4, kt)
"""

import os
import sys
from pathlib import Path
from typing import Optional

import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils

# --- PATH SETUP END ---

PLASTICS_CATEGORY = "primary_plastics"


def process_plastics_remind_mfa(
    input_file: str,
    output_file: str,
    mode: str,
    verbose: bool = True,
) -> Optional[str]:
    """
    Process one remind-mfa plastics CSV into a model-input parquet.

    Args:
        input_file: Path to the remind-mfa CSV (fabrication or production).
        output_file: Path to the output parquet file.
        mode: "fabrication" (A_6c demand, Mt) or "production" (A_4c, kt).
        verbose: Print progress messages.

    Returns:
        Path to output file if successful, None otherwise.
    """
    input_file = Path(input_file)
    output_file = Path(output_file)

    if mode not in ("fabrication", "production"):
        raise ValueError(f"mode must be 'fabrication' or 'production', got '{mode}'.")

    if not input_file.exists():
        if verbose:
            print(f"Error: remind-mfa plastics file not found: {input_file}")
        return None

    exclude_materials = utils.get_config().get("plastics_mfa", {}).get("exclude_materials", [])

    if verbose:
        print(f">>> Processing plastics remind-mfa data ({mode})")
        print(f"    Input: {input_file}")
        print(f"    Output: {output_file}")
        print(f"    Excluded materials: {exclude_materials}")

    try:
        df = pd.read_csv(input_file)

        required = {"Time", "Region", "Material", "value"}
        missing = required - set(df.columns)
        if missing:
            raise KeyError(f"remind-mfa plastics file is missing columns: {sorted(missing)}")

        if verbose:
            print(f"    Loaded {len(df):,} rows")
            print(f"    Time range: {df['Time'].min()} - {df['Time'].max()}")
            print(f"    Regions: {sorted(df['Region'].unique())}")
            print(f"    Materials: {sorted(df['Material'].unique())}")

        # Keep polymers + rubbers; drop textile fibres to match the traded
        # primary_plastics composite scope.
        unknown_excludes = set(exclude_materials) - set(df["Material"].unique())
        if unknown_excludes and verbose:
            print(
                f"    Warning: excluded materials not present in data: {sorted(unknown_excludes)}"
            )
        df = df[~df["Material"].isin(exclude_materials)]

        # Sum mass over Material (and Element, for the fabrication file) per region-year.
        grouped = df.groupby(["Time", "Region"], as_index=False)["value"].sum()
        grouped = grouped.rename(columns={"Region": "region"})

        if mode == "fabrication":
            # Mirror the A_6b fabrication schema: Time, region, value_mt (Mt).
            out = grouped.copy()
            out["value_mt"] = out["value"] / 1e6
            out = out[["Time", "region", "value_mt"]]
        else:
            # Mirror the A_4 production schema: Year, region, category, quantity (kt).
            out = grouped.rename(columns={"Time": "Year"})
            out["category"] = PLASTICS_CATEGORY
            out["quantity"] = out["value"] / 1e3
            out = out[["Year", "region", "category", "quantity"]]

        if verbose:
            value_col = "value_mt" if mode == "fabrication" else "quantity"
            unit = "Mt" if mode == "fabrication" else "kt"
            print(f"    Output rows: {len(out):,}")
            print(
                f"    Value range ({unit}): {out[value_col].min():.2f} - {out[value_col].max():.2f}"
            )

        output_file.parent.mkdir(parents=True, exist_ok=True)
        out.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")

        if verbose:
            print(f"    Saved: {output_file}")
            print(f"    File size: {os.path.getsize(output_file) / 1024**2:.2f} MB")

        return str(output_file)

    except Exception as e:
        if verbose:
            print(f"    Error processing plastics remind-mfa data: {e}")
            import traceback

            traceback.print_exc()
        return None
