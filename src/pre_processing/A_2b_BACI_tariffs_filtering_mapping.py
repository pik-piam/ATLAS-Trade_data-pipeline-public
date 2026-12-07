#!/usr/bin/env python3
"""Process A_2b: BACI tariff data for specified year and HS2 chapter."""

import sys
from pathlib import Path
import pandas as pd

from src import utils


def get_hs2_range(hs_chapter):
    """
    Get the HS6 range for a specific HS2 chapter.

    Works for any 2-digit HS chapter (e.g. 26/72/73 for steel, 39/40 for the
    primary-plastics composite good): all HS6 codes under chapter XX span
    [XX0100, XX9999].

    Args:
        hs_chapter: int - HS2 chapter code (e.g. 26, 39, 40, 72, 73)

    Returns:
        tuple of (min_hs6, max_hs6) for that chapter
    """
    hs_chapter = int(hs_chapter)
    if not (1 <= hs_chapter <= 99):
        raise ValueError(f"Invalid HS2 chapter: {hs_chapter}")
    return (hs_chapter * 10000 + 100, hs_chapter * 10000 + 9999)


def _write_empty_tariff_output(output_file, hs_chapter, year):
    """Write an empty parquet with the expected final schema when nothing matched."""
    empty_df = pd.DataFrame(
        {
            "year": pd.Series([], dtype="int32"),
            "hs4": pd.Series([], dtype="int32"),
            "k": pd.Series([], dtype="int32"),
            "exp_iso3": pd.Series([], dtype="string"),
            "exp_region": pd.Series([], dtype="string"),
            "imp_iso3": pd.Series([], dtype="string"),
            "imp_region": pd.Series([], dtype="string"),
            "tariff_ad-valorem": pd.Series([], dtype="float64"),
        }
    )
    empty_df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved HS{hs_chapter} Y{year}: 0 rows (empty file)")


def filter_tariff_data_by_year_hs(
    tariff_input, region_map_file, output_file, year, hs_chapter, region_col="RegionCode"
):
    """
    Filter the bulk-filtered BACI tariff parquet (see A_2b_BACI_tariffs_filtering_bulk) for a
    specific HS2 chapter and map exporter/importer ISO3 codes to regions.

    Args:
        tariff_input: str - Path to the local bulk-filtered parquet (all HS chapters, one year)
        region_map_file: str - Path to region mapping CSV file
        output_file: str - Path to output parquet file
        year: int - Year (must be in TARIFF_YEARS: 2001, 2004, 2007, 2010, 2013, 2016, 2019)
        hs_chapter: int - HS2 chapter code (26, 72, 73)
        region_col: str - Region column to use for mapping (default "RegionCode")

    Returns:
        Path to output parquet file
    """
    print(f">>> Processing BACI Tariffs (Year={year}, HS={hs_chapter}, Region: {region_col})...")

    # Convert to Path objects
    tariff_file = Path(tariff_input)
    output_file = Path(output_file)

    if not tariff_file.exists():
        print(f"Error: Tariff file not found: {tariff_file}")
        return None

    # Get HS2 range for this chapter
    min_hs6, max_hs6 = get_hs2_range(hs_chapter)
    print(f"   Filtering for HS chapter {hs_chapter}: HS6 range [{min_hs6}, {max_hs6}]")

    # Ensure output directory exists
    output_file.parent.mkdir(parents=True, exist_ok=True)

    # Load region mapping
    df_regions = utils.load_and_clean_region_map(region_map_file)

    # Read the local bulk parquet with predicate pushdown - only rows for this HS chapter are
    # materialized, so this is cheap even though the bulk file covers all configured chapters.
    df = pd.read_parquet(
        tariff_file,
        engine="pyarrow",
        filters=[("k", ">=", min_hs6), ("k", "<=", max_hs6)],
    )

    if df.empty:
        print(f"   No matching tariff data for HS{hs_chapter} Y{year} - creating empty output file")
        _write_empty_tariff_output(output_file, hs_chapter, year)
        return output_file

    # Map ISO3 codes using region mapping
    df_mapped = utils.iso3_to_region(df, df_regions, region_col=region_col)
    df_mapped = df_mapped.dropna(subset=["exp_region", "imp_region"])

    if df_mapped.empty:
        _write_empty_tariff_output(output_file, hs_chapter, year)
        return output_file

    df_mapped = df_mapped.drop(columns=["i", "j"])

    # Select columns - EXCLUDE atlas columns (they're redundant; A_2 provides them and
    # A_2c doesn't use A_2b's region columns)
    base_cols = [
        "year",
        "hs4",
        "k",
        "exp_iso3",
        "exp_region",
        "imp_iso3",
        "imp_region",
        "tariff_ad-valorem",
    ]
    final_cols = [c for c in base_cols if c in df_mapped.columns]
    df_mapped = df_mapped[final_cols]

    df_mapped.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved HS{hs_chapter} Y{year}: {len(df_mapped):,} rows -> {output_file.name}")

    return output_file


if __name__ == "__main__":
    if len(sys.argv) != 6:
        print(
            "Usage: python A_2b_BACI_tariffs_filtering_mapping.py <tariff_input> <region_map> "
            "<output_file> <year> <hs_chapter>"
        )
        print("  tariff_input: Path to input tariff file")
        print("  region_map: Path to region mapping file")
        print("  output_file: Path to output parquet file")
        print("  year: Trade year (e.g., 2000)")
        print("  hs_chapter: HS2 chapter code (26, 72, or 73)")
        sys.exit(1)

    tariff_input = sys.argv[1]
    region_map = sys.argv[2]
    output_file = sys.argv[3]
    year = int(sys.argv[4])
    hs_chapter = int(sys.argv[5])

    filter_tariff_data_by_year_hs(tariff_input, region_map, output_file, year, hs_chapter)
