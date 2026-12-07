import sys
from pathlib import Path
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils
from config import definitions as defs

# Broad HS keep-lists (union of ALL unctad.hs_codes_* lists). Kept intentionally broad so this
# expensive raw-filter need not be re-run when unctad.active_hs_code_lists is toggled; A_3b then
# narrows to the active set per chapter.
_CONFIG = utils.get_config()
KEEP_HS4 = utils.get_all_hs4_codes(_CONFIG)
KEEP_HS2 = utils.get_all_hs2_codes(_CONFIG)

# --- PATH SETUP END ---


def filter_unctad_raw_data():
    print(">>> 1. Loading Region Mapping...")
    df_regions = utils.load_and_clean_region_map(defs.REGION_MAP_PATH_RAW)

    # Create the fast lookup dictionary using the new util function
    unm49_lookup = utils.create_unm49_to_region_dict(df_regions)
    print(f"    Region lookup built for {len(unm49_lookup)} codes.")

    # Loop through years defined in definitions
    for year in defs.UNCTAD_YEARS:
        input_file = defs.UNCTAD_TRANSPORT_FOLDER / f"US_TransportCosts_{year}{year}.csv"
        output_file = defs.UNCTAD_TRANSPORT_FOLDER / f"filtered_transport_costs_{year}.csv"

        if not input_file.exists():
            print(f"Skipping {year}: Input file not found ({input_file})")
            continue

        print(f">>> Processing {year}...")

        first_chunk = True
        chunk_size = 1_000_000

        # Read in chunks
        reader = pd.read_csv(input_file, chunksize=chunk_size, dtype=str)

        for i, chunk in enumerate(reader, 1):
            # 1. Filter by HS Codes (HS4 or HS2) -- broad union of all defined hs_codes_* lists so
            #    this expensive step need not be re-run when the active set is toggled.
            mask = chunk["Product"].str[:4].isin(KEEP_HS4) | chunk["Product"].str[:2].isin(KEEP_HS2)
            chunk = chunk.loc[mask].copy()
            if chunk.empty:
                continue

            # 2. Drop "Missing value" / "Footnote" columns
            cols_to_drop = [c for c in chunk.columns if "Missing value" in c or "Footnote" in c]
            chunk.drop(columns=cols_to_drop, inplace=True)

            # 3. Clean numeric columns and drop empty rows
            #    (Ensure key columns exist before checking)
            present_key_cols = [c for c in defs.UNCTAD_KEY_COLUMNS if c in chunk.columns]
            chunk.dropna(subset=present_key_cols, how="all", inplace=True)

            # 4. Filter Mode = "All modes"
            if "TransportMode Label" in chunk.columns:
                chunk["TransportMode Label"] = chunk["TransportMode Label"].str.strip()
                chunk = chunk[chunk["TransportMode Label"] == "All modes"]

            # 5. Filter Excluded Origins/Destinations
            chunk = chunk[
                (~chunk["Origin"].isin(defs.UNCTAD_EXCLUDE_ORIG_DEST))
                & (~chunk["Destination"].isin(defs.UNCTAD_EXCLUDE_ORIG_DEST))
            ]

            if chunk.empty:
                continue

            # 6. Map Regions using Utils
            chunk = utils.map_unctad_chunk(chunk, unm49_lookup, "Origin")
            chunk = utils.map_unctad_chunk(chunk, unm49_lookup, "Destination")

            # 7. Drop labels
            chunk.drop(columns=["Origin Label", "Destination Label"], errors="ignore", inplace=True)

            # 8. Compute Distance (Specific logic kept here as it's not generic)
            chunk["Kilograms"] = pd.to_numeric(chunk["Kilograms"], errors="coerce")
            chunk["Transport work in ton-km"] = pd.to_numeric(
                chunk["Transport work in ton-km"], errors="coerce"
            )

            chunk["Distance (1000 km)"] = chunk.apply(
                lambda row: (
                    row["Transport work in ton-km"] / row["Kilograms"]
                    if pd.notna(row["Transport work in ton-km"])
                    and pd.notna(row["Kilograms"])
                    and row["Kilograms"] != 0
                    else pd.NA
                ),
                axis=1,
            )

            # 9. Write to CSV
            mode = "w" if first_chunk else "a"
            header = first_chunk
            chunk.to_csv(output_file, index=False, mode=mode, header=header)
            first_chunk = False

            print(f"    Chunk {i} processed.")

        print(f"    Saved: {output_file}")


if __name__ == "__main__":
    filter_unctad_raw_data()
