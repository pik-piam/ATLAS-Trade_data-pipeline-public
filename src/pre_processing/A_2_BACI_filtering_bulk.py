#!/usr/bin/env python3
"""Process A_2 (bulk): BACI trade data for one year, all configured HS chapters at once."""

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

with open(repo_root / "config.yaml") as f:
    CONFIG = yaml.safe_load(f)

HS_CHAPTERS = [int(h) for h in CONFIG["hs_chapters"]]

# --- PATH SETUP END ---


def filter_baci_bulk_by_year(baci_input, output_file, year):
    """
    Bulk-filter one BACI trade year's raw CSV to all HS chapters in config.yaml.

    Collapses what would otherwise be one full-file network read per HS chapter into a
    single streamed pass. Region mapping is deliberately NOT done here (see
    A_2_BACI_filtering.filter_baci_data_by_year_hs) so region-map edits don't force
    re-reading this multi-hundred-MB raw file from the network share again.

    Args:
        baci_input: str - Path to input BACI CSV file (BACI_HS96_Y{year}_V202601.csv)
        output_file: str - Path to output parquet file (all configured HS chapters)
        year: int - BACI trade year

    Returns:
        Path to output parquet file
    """
    print(f">>> Bulk-filtering BACI Trade (Year={year}) for HS chapters {HS_CHAPTERS}...")

    baci_file = Path(baci_input)
    output_file = Path(output_file)

    if not baci_file.exists():
        print(f"Error: BACI file not found: {baci_file}")
        return None

    output_file.parent.mkdir(parents=True, exist_ok=True)

    # Stream CSV in chunks to avoid loading full file into RAM
    chunk_size = 500_000
    reader = pd.read_csv(
        baci_file, usecols=["i", "j", "k", "v", "q"], chunksize=chunk_size, low_memory=False
    )

    rows_written = 0
    total_rows = 0
    writer = None

    for chunk in reader:
        total_rows += len(chunk)

        hs2 = chunk["k"] // 10000
        chunk = chunk[hs2.isin(HS_CHAPTERS)]
        if chunk.empty:
            continue

        chunk = chunk.copy()
        chunk["hs4"] = chunk["k"] // 100
        chunk["year"] = year
        chunk = chunk[["year", "hs4", "k", "i", "j", "v", "q"]]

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
        print(f"   No matching trade data for Y{year} - creating empty output file")
        empty_df = pd.DataFrame(
            {
                "year": pd.Series([], dtype="int32"),
                "hs4": pd.Series([], dtype="int32"),
                "k": pd.Series([], dtype="int32"),
                "i": pd.Series([], dtype="int32"),
                "j": pd.Series([], dtype="int32"),
                "v": pd.Series([], dtype="float64"),
                "q": pd.Series([], dtype="float64"),
            }
        )
        empty_df.to_parquet(output_file, index=False, compression="snappy", engine="pyarrow")
        print(f"   Saved bulk Y{year}: 0 rows (empty file)")

    return output_file


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: python A_2_BACI_filtering_bulk.py <baci_input> <output_file> <year>")
        print("  baci_input: Path to input BACI CSV file (BACI_HS96_Y{year}_V202601.csv)")
        print("  output_file: Path to output parquet file (all configured HS chapters)")
        print("  year: BACI trade year (e.g., 2016)")
        sys.exit(1)

    baci_input = sys.argv[1]
    output_file = sys.argv[2]
    year = int(sys.argv[3])

    filter_baci_bulk_by_year(baci_input, output_file, year)
