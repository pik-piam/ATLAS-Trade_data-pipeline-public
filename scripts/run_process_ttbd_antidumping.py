"""
Process World Bank Temporary Trade Barriers Database (TTBD)
Anti-Dumping (AD) and Countervailing Duty (CVD) Measures into tidy format.

Output format:
    year, importer (iso3), exporter (iso3), hs8,
    ad_valorem_min, ad_valorem_max, ad_valorem_average,
    year_coverage_pct, measure_type

The script expands measures across multiple years and calculates
year_coverage_pct based on start/end dates within each year.
Consolidates AD and CVD data into a single output file.
"""

import sys
from pathlib import Path
import pandas as pd
import numpy as np
from datetime import datetime

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))
# --- PATH SETUP END ---

# Data paths
TTBD_DIR = repo_root / "data" / "raw_data" / "Temporary_Trade_Barriers_Database"
AD_DIR = TTBD_DIR / "Global antidumping measures"
CVD_DIR = TTBD_DIR / "Global countervailing measures"
OUTPUT_DIR = repo_root / "data" / "processed_data"
OUTPUT_FILE = OUTPUT_DIR / "temporary_trade_barriers_tidy.parquet"


def get_year_coverage_percentage(start_date, end_date, target_year):
    """
    Calculate what percentage of a target year is covered by the measure.

    Args:
        start_date: datetime object (measure start)
        end_date: datetime object (measure end)
        target_year: int (year to check coverage for)

    Returns:
        float between 0.0 and 1.0
    """
    year_start = datetime(target_year, 1, 1)
    year_end = datetime(target_year, 12, 31)

    # If measure doesn't overlap with target year
    if end_date < year_start or start_date > year_end:
        return 0.0

    # Calculate overlap period
    overlap_start = max(start_date, year_start)
    overlap_end = min(end_date, year_end)

    # Calculate days in overlap
    overlap_days = (overlap_end - overlap_start).days + 1

    # Calculate days in target year
    year_days = 365 if target_year % 4 != 0 else 366  # Leap year check

    return round(overlap_days / year_days, 2)


def parse_date_column(date_val):
    """
    Parse date in MM/DD/YYYY format from the TTBD files.
    Handles: datetime objects, strings, NaT, None, empty strings, ".".

    Returns:
        datetime object or None
    """
    if pd.isna(date_val):
        return None

    if isinstance(date_val, datetime):
        return date_val

    if isinstance(date_val, str):
        date_val = date_val.strip()

        # Skip empty strings and "."
        if not date_val or date_val == ".":
            return None

        # Try MM/DD/YYYY format
        try:
            return datetime.strptime(date_val, "%m/%d/%Y")
        except ValueError:
            return None

    return None


def process_trade_measure_file(file_path, importer_iso3, measure_type, config):
    """
    Process a single trade measure (AD or CVD) file.

    Args:
        file_path: Path to xls file
        importer_iso3: ISO3 code of the country imposing the measure
        measure_type: 'AD' or 'CVD'
        config: Dictionary with column name configuration
            - 'start_col': start date column name
            - 'end_col': end date column name
            - 'min_margin_col': min margin column name (None if not found)
            - 'max_margin_col': max margin column name (None if not found)

    Returns:
        DataFrame with tidy trade measure data
    """
    print(f"   Processing {file_path.name} (importer: {importer_iso3})...")

    # Read Master sheet (measure-level info)
    try:
        # Try to find the Master sheet
        xl_file = pd.ExcelFile(file_path)
        master_sheet = [s for s in xl_file.sheet_names if "Master" in s][0]
        df_master = pd.read_excel(file_path, sheet_name=master_sheet)
    except Exception as e:
        print(f"      ERROR: Could not read Master sheet from {file_path.name}: {e}")
        return None

    print(f"      Master sheet: {len(df_master)} records")

    # Standardize column names (case-insensitive search)
    df_master.columns = df_master.columns.str.strip().str.lower()

    # Find key columns by known names
    case_id_col = None
    for col in df_master.columns:
        if "case_id" in col or "case" in col.lower():
            case_id_col = col
            break

    # Map column names (case-insensitive)
    cols_lower = {col.lower(): col for col in df_master.columns}
    exporter_col = cols_lower.get("inv_cty_code", None)
    start_col = cols_lower.get(config["start_col"].lower(), None)
    end_col = cols_lower.get(config["end_col"].lower(), None)

    # Find case_id if not already found
    if case_id_col is None:
        for col_lower, col_actual in cols_lower.items():
            if "case" in col_lower:
                case_id_col = col_actual
                break

    # Find margin columns
    min_margin_col = None
    max_margin_col = None
    for col in df_master.columns:
        col_lower = col.lower()
        if config.get("min_margin_col") and config["min_margin_col"].lower() in col_lower:
            min_margin_col = col
        if config.get("max_margin_col") and config["max_margin_col"].lower() in col_lower:
            max_margin_col = col

    if not all([case_id_col, exporter_col, start_col, end_col]):
        print(
            f"      WARNING: Could not find all required columns. Available columns: {list(df_master.columns)}"
        )
        print(
            f"         Found: case_id={case_id_col}, exporter={exporter_col}, start={start_col}, end={end_col}"
        )
        return None

    # Read Products sheet (case to HS code mapping)
    try:
        products_sheet = [s for s in xl_file.sheet_names if "Product" in s][0]
        df_products = pd.read_excel(file_path, sheet_name=products_sheet)
    except Exception as e:
        print(f"      ERROR: Could not read Products sheet: {e}")
        return None

    print(f"      Products sheet: {len(df_products)} records")

    df_products.columns = df_products.columns.str.strip().str.lower()
    product_case_col = next((c for c in df_products.columns if "case" in c or "id" in c), None)
    hs_col = next(
        (
            c
            for c in df_products.columns
            if "hs" in c and ("code" in c or "digit" in c or "product" in c)
        ),
        None,
    )

    if not all([product_case_col, hs_col]):
        print("      WARNING: Could not find required columns in Products sheet")
        print(f"         Found: case_id={product_case_col}, hs={hs_col}")
        return None

    # Merge Master and Products
    df_merged = df_master.merge(
        df_products[[product_case_col, hs_col]],
        left_on=case_id_col,
        right_on=product_case_col,
        how="left",
    )

    # Remove rows without HS codes
    df_merged = df_merged.dropna(subset=[hs_col])
    print(f"      After merge with products: {len(df_merged)} records")

    # Parse dates
    df_merged["start_date"] = df_merged[start_col].apply(parse_date_column)
    df_merged["end_date"] = df_merged[end_col].apply(parse_date_column)

    # Remove records without valid dates
    df_merged = df_merged.dropna(subset=["start_date", "end_date"])
    print(f"      After date parsing: {len(df_merged)} records")

    # If no valid records, skip this file
    if len(df_merged) == 0:
        print("      No valid date records found")
        return None

    # Parse margins (convert from 0-100 to 0.00-1.00)
    if min_margin_col:
        df_merged["margin_min"] = pd.to_numeric(df_merged[min_margin_col], errors="coerce") / 100.0
    else:
        df_merged["margin_min"] = np.nan

    if max_margin_col:
        df_merged["margin_max"] = pd.to_numeric(df_merged[max_margin_col], errors="coerce") / 100.0
    else:
        df_merged["margin_max"] = np.nan

    # Calculate average margin
    df_merged["margin_avg"] = (df_merged["margin_min"] + df_merged["margin_max"]) / 2.0

    # Try to get exporter ISO3 code (may need conversion)
    # For now, keep the exporter name as provided
    df_merged["exporter_name"] = df_merged[exporter_col]

    # Expand to multiple years
    rows_list = []
    for _, row in df_merged.iterrows():
        try:
            # Convert HS code to 8-digit string
            hs8_code = str(int(row[hs_col])).zfill(8)
        except (ValueError, TypeError):
            # Skip rows with invalid HS codes
            continue

        start_year = int(row["start_date"].year)
        end_year = int(row["end_date"].year)

        for year in range(start_year, end_year + 1):
            coverage = get_year_coverage_percentage(row["start_date"], row["end_date"], year)

            # Only include if there's actual coverage
            if coverage > 0:
                rows_list.append(
                    {
                        "year": year,
                        "importer": importer_iso3,
                        "exporter": row["exporter_name"],
                        "hs8": hs8_code,
                        "ad_valorem_min": row["margin_min"],
                        "ad_valorem_max": row["margin_max"],
                        "ad_valorem_average": row["margin_avg"],
                        "year_coverage_pct": coverage,
                        "measure_type": measure_type,
                        "case_id": row[case_id_col],
                    }
                )

    if rows_list:
        df_tidy = pd.DataFrame(rows_list)
        print(f"      Expanded to {len(df_tidy)} year-specific records")
        return df_tidy
    else:
        print("      No valid year-coverage combinations found")
        return None


def process_all_trade_measures(measure_dir, file_pattern, measure_type, config):
    """
    Process all trade measure files (AD or CVD) and consolidate into one output.

    Args:
        measure_dir: Directory containing measure files
        file_pattern: Glob pattern for files (e.g., "GAD-*.xls" or "GCVD-*.xls")
        measure_type: 'AD' or 'CVD'
        config: Dictionary with column configuration

    Returns:
        DataFrame with consolidated tidy data
    """
    print(f"\n>>> Processing {measure_type} Measures from: {measure_dir}")

    if not measure_dir.exists():
        print(f"ERROR: Directory not found: {measure_dir}")
        return None

    # Find all measure files
    files = sorted(
        list(measure_dir.glob(f"{file_pattern}.xls"))
        + list(measure_dir.glob(f"{file_pattern}.xlsx"))
    )
    print(f"Found {len(files)} {measure_type} files")

    all_dfs = []

    for file_path in files:
        # Extract ISO3 code from filename (e.g., GAD-USA.xls -> USA)
        filename = file_path.stem  # Remove extension
        iso3 = filename.split("-")[1] if "-" in filename else None

        if not iso3:
            print(f"WARNING: Could not extract ISO3 from filename: {file_path.name}")
            continue

        df_tidy = process_trade_measure_file(file_path, iso3, measure_type, config)

        if df_tidy is not None and len(df_tidy) > 0:
            all_dfs.append(df_tidy)
            print(f"      [OK] Processed {iso3}: {len(df_tidy)} records added")
        else:
            print(f"      [SKIP] Skipped {iso3}: No data")

    if not all_dfs:
        print(f"No {measure_type} data processed from any files")
        return None

    # Consolidate all dataframes
    df_consolidated = pd.concat(all_dfs, ignore_index=True)
    print(f"\n>>> {measure_type} Consolidated Data Summary:")
    print(f"    Total records: {len(df_consolidated):,}")
    print(f"    Year range: {df_consolidated['year'].min()} - {df_consolidated['year'].max()}")
    print(f"    Unique importers: {df_consolidated['importer'].nunique()}")
    print(f"    Unique exporters: {df_consolidated['exporter'].nunique()}")
    print(f"    Unique HS8 codes: {df_consolidated['hs8'].nunique()}")

    return df_consolidated


def main():
    print("\n" + "=" * 80)
    print("PROCESSING WORLD BANK TEMPORARY TRADE BARRIERS DATABASE")
    print("Anti-Dumping and Countervailing Duty Measures")
    print("=" * 80)

    # Configuration for different measure types
    ad_config = {
        "start_col": "p_ad_date",
        "end_col": "f_ad_date",
        "min_margin_col": "none",  # AD files don't seem to have margin columns
        "max_margin_col": "none",
    }

    cvd_config = {
        "start_col": "p_cvd_date",
        "end_col": "f_cvd_date",
        "min_margin_col": "wto_margin_min",
        "max_margin_col": "wto_margin_max",
    }

    # Process both measure types
    df_ad = process_all_trade_measures(AD_DIR, "GAD-*", "AD", ad_config)
    df_cvd = process_all_trade_measures(CVD_DIR, "GCVD-*", "CVD", cvd_config)

    # Consolidate AD and CVD data
    all_data = []
    if df_ad is not None:
        all_data.append(df_ad)
    if df_cvd is not None:
        all_data.append(df_cvd)

    if not all_data:
        print("ERROR: No data could be processed")
        return

    df_combined = pd.concat(all_data, ignore_index=True)

    # Create output directory
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Reorder columns for final output
    columns_order = [
        "year",
        "importer",
        "exporter",
        "hs8",
        "ad_valorem_min",
        "ad_valorem_max",
        "ad_valorem_average",
        "year_coverage_pct",
        "measure_type",
        "case_id",
    ]

    df_output = df_combined[[c for c in columns_order if c in df_combined.columns]].copy()

    # Sort for consistency
    df_output = df_output.sort_values(
        by=["year", "importer", "exporter", "hs8", "measure_type"]
    ).reset_index(drop=True)

    # Save to parquet
    print(f"\n>>> Saving output to: {OUTPUT_FILE}")
    df_output.to_parquet(OUTPUT_FILE, engine="pyarrow", compression="snappy", index=False)

    file_size_mb = OUTPUT_FILE.stat().st_size / (1024**2)
    print("    Saved successfully!")
    print(f"    File size: {file_size_mb:.2f} MB")
    print(f"    Rows: {len(df_output):,}")
    print(f"    Columns: {list(df_output.columns)}")

    # Print data summary
    print("\n>>> Combined Data Summary:")
    print(f"    Total rows: {len(df_output):,}")
    print(f"    Year range: {df_output['year'].min()} - {df_output['year'].max()}")
    print(f"    Importers: {df_output['importer'].nunique()}")
    print(f"    Exporters: {df_output['exporter'].nunique()}")
    print(f"    HS8 products: {df_output['hs8'].nunique()}")
    print(f"    Measure types: {df_output['measure_type'].unique().tolist()}")
    print("    Records by measure type:")
    print(df_output["measure_type"].value_counts().to_string())

    print("\n>>> Sample records:")
    print(df_output.head(10).to_string())

    print("\n" + "=" * 80)
    print("PROCESSING COMPLETE")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()
