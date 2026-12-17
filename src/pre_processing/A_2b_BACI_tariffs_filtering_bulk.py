#!/usr/bin/env python3
"""Process A_2b (bulk): BACI tariff data for one year, all configured HS chapters at once."""

import sys
from pathlib import Path
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

# --- PATH SETUP START ---
repo_root = Path(__file__).resolve().parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src.pre_processing.A_2b_BACI_tariffs_filtering_mapping import get_hs2_range

# Load config.yaml at module level
with open(repo_root / "config.yaml") as f:
    CONFIG = yaml.safe_load(f)

HS_CHAPTERS = [int(h) for h in CONFIG["hs_chapters"]]
HS2_RANGES = [get_hs2_range(c) for c in HS_CHAPTERS]

# --- PATH SETUP END ---


def filter_tariff_bulk_by_year(tariff_input, output_file, year):
    """
    Bulk-filter one tariff year's raw BACI file to all HS chapters in config.yaml.

    Collapses what would otherwise be one full-file network read per HS chapter into a
    single streamed pass. Region mapping is deliberately NOT done here (see
    A_2b_BACI_tariffs_filtering_mapping.filter_tariff_data_by_year_hs) so region-map edits
    don't force re-reading this multi-GB raw file from the network share again.

    Args:
        tariff_input: str - Path to input tariff CSV file (mmhs6_{year}.csv)
        output_file: str - Path to output parquet file (all configured HS chapters)
        year: int - Tariff year (must be in config.yaml tariff_years)

    Returns:
        Path to output parquet file
    """
    print(f">>> Bulk-filtering BACI Tariffs (Year={year}) for HS chapters {HS_CHAPTERS}...")

    tariff_file = Path(tariff_input)
    output_file = Path(output_file)

    if not tariff_file.exists():
        print(f"Error: Tariff file not found: {tariff_file}")
        return None

    output_file.parent.mkdir(parents=True, exist_ok=True)

    # Stream CSV in chunks to avoid loading full file into RAM
    chunk_size = 500_000
    chunks = pd.read_csv(
        tariff_file,
        usecols=["exporter", "importer", "hs6_2007", "adv"],
        chunksize=chunk_size,
    )

    rows_written = 0
    total_rows = 0
    writer = None

    for chunk in chunks:
        total_rows += len(chunk)

        chunk.rename(
            columns={
                "hs6_2007": "k",
                "exporter": "i",
                "importer": "j",
                "adv": "tariff_ad-valorem",
            },
            inplace=True,
        )

        # Filter to the union of all configured HS2 chapters' HS6 ranges
        mask = False
        for min_hs6, max_hs6 in HS2_RANGES:
            mask = mask | ((chunk["k"] >= min_hs6) & (chunk["k"] <= max_hs6))
        chunk = chunk[mask]
        if chunk.empty:
            continue

        chunk["hs4"] = chunk["k"] // 100
        chunk["year"] = year
        chunk = chunk[["year", "hs4", "k", "i", "j", "tariff_ad-valorem"]].copy()

        if writer is None:
            table = pa.Table.from_pandas(chunk, preserve_index=False)
            writer = pq.ParquetWriter(str(output_file), table.schema, compression="snappy")
        else:
            table = pa.Table.from_pandas(
                chunk, schema=writer.schema, preserve_index=False, safe=False
            )

        writer.write_table(table)
        rows_written += len(chunk)

    if writer is not None:
        writer.close()
        print(f"   Saved bulk Y{year}: {rows_written:,}/{total_rows:,} rows -> {output_file.name}")
    else:
        print(f"   No matching tariff data for Y{year} - creating empty output file")
        empty_df = pd.DataFrame(
            {
                "year": pd.Series([], dtype="int32"),
                "hs4": pd.Series([], dtype="int32"),
                "k": pd.Series([], dtype="int32"),
                "i": pd.Series([], dtype="string"),
                "j": pd.Series([], dtype="string"),
                "tariff_ad-valorem": pd.Series([], dtype="float64"),
            }
        )
        empty_df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
        print(f"   Saved bulk Y{year}: 0 rows (empty file)")

    return output_file


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(
            "Usage: python A_2b_BACI_tariffs_filtering_bulk.py <tariff_input> <output_file> <year>"
        )
        print("  tariff_input: Path to input tariff CSV file (mmhs6_{year}.csv)")
        print("  output_file: Path to output parquet file (all configured HS chapters)")
        print("  year: Tariff year (e.g., 2001)")
        sys.exit(1)

    tariff_input = sys.argv[1]
    output_file = sys.argv[2]
    year = int(sys.argv[3])

    filter_tariff_bulk_by_year(tariff_input, output_file, year)
