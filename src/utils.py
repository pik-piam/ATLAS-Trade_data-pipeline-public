# Data processing and utility functions for ATLAS-Trade pipeline
import sys
from pathlib import Path
import pandas as pd
import numpy as np
from numpy import char as np_char  # Modern way to import char functions
from cet_units import Quantity as Q
import json
import yaml

# --- PATH SETUP START ---
# Get the path to 'repo_root'
# parents[0] = src
# parents[1] = repo_root
current_path = Path(__file__).resolve()
repo_root = current_path.parent.parent  # Updated to get repo_root directly

# Add repo_root to sys.path so we can import 'config'
if str(repo_root) not in sys.path:
    sys.path.append(str(repo_root))

# =====================================================================================
# CONFIG LOADING FROM YAML (NEW - Single Source of Truth)
# =====================================================================================


def load_config(config_path=None):
    """
    Load configuration from config.yaml file and prepare it for use.
    Resolves paths relative to repo root and computes composite WorldSteel products.

    Parameters:
    -----------
    config_path : str or Path, optional
        Path to config.yaml. If None, uses config.yaml from repo root.

    Returns:
    --------
    dict
        Configuration dictionary with resolved paths and computed values
    """
    if config_path is None:
        config_path = repo_root / "config.yaml"

    config_path = Path(config_path)

    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    # Load YAML
    with open(config_path, "r") as f:
        config = yaml.safe_load(f)

    # Path resolution (incl. the ATLAS_RAW_DATA/ATLAS_CBAM_DATA env overrides) lives
    # entirely in config/paths.py. Populate config['paths'] from it as absolute strings
    # for backward compatibility with any code reading config['paths'][...].
    from config import paths as _paths

    config.setdefault("paths", {})
    config["paths"].update(
        {
            "base_dir": str(_paths.REPO_ROOT),
            "raw_data": str(_paths.RAW_DATA),
            "cbam_data": str(_paths.CBAM_DATA),
            "baci_data": str(_paths.BACI_HS92),
            "baci_tariffs": str(_paths.BACI_TARIFFS),
            "processed_data": str(_paths.PROCESSED_DATA),
            "model_inputs": str(_paths.MODEL_INPUTS),
            "config_dir": str(_paths.REPO_ROOT / "config"),
            "scripts_dir": str(_paths.REPO_ROOT / "scripts"),
        }
    )

    # Compute composite products (aggregates of individual products) by expanding
    # references. Used for both the WorldSteel (steel) and plastics product maps.
    def _expand_composites(products, composites_spec):
        composites = {}
        for comp_name, comp_spec in composites_spec.items():
            if isinstance(comp_spec, list) and len(comp_spec) > 0:
                # If it's already a list of HS codes, keep it
                if isinstance(comp_spec[0], int):
                    composites[comp_name] = comp_spec
                # If it's a list of references to other products/composites
                elif isinstance(comp_spec[0], str):
                    expanded = []
                    for ref in comp_spec:
                        if ref in products:
                            expanded.extend(products[ref])
                        elif ref in composites:
                            expanded.extend(composites[ref])
                    composites[comp_name] = expanded
        return composites

    # Compute composite WorldSteel products (based on individual products)
    if "worldsteel_products" in config and "worldsteel_composites" in config:
        config["worldsteel_products"].update(
            _expand_composites(config["worldsteel_products"], config["worldsteel_composites"])
        )

    # Compute composite plastics products (primary-plastics composite good)
    if "plastics_materials" in config and "plastics_composites" in config:
        config["plastics_materials"].update(
            _expand_composites(config["plastics_materials"], config["plastics_composites"])
        )

    # Helper: extract HS4 codes from HS6 definitions
    config["used_hs4_codes"] = get_used_hs4_codes_from_config(config)

    return config


def get_used_hs4_codes_from_config(config):
    """
    Extract unique HS4 codes from HS6 definitions in config.
    Mirrors the logic from definitions.get_used_hs4_codes().

    Parameters:
    -----------
    config : dict
        Configuration loaded from YAML

    Returns:
    --------
    set
        Unique HS4 codes derived from HS6 product definitions
    """
    hs4_codes = set()

    if "hs_to_worldsteel_map" not in config or "individual" not in config["hs_to_worldsteel_map"]:
        return hs4_codes

    # Get individual category -> product reference mapping
    individual_map = config["hs_to_worldsteel_map"]["individual"]
    products = config.get("worldsteel_products", {})

    # Iterate through individual categories and extract HS4 codes
    for product_ref in individual_map.values():
        if product_ref in products:
            hs6_codes = products[product_ref]
            for hs6_code in hs6_codes:
                try:
                    hs4_code = int(hs6_code) // 100
                    hs4_codes.add(hs4_code)
                except (ValueError, TypeError):
                    continue

    return hs4_codes


def get_active_hs4_codes(config):
    """
    HS4 keep-list for the materials the pipeline ACTIVELY processes (A_3b onward).

    Unions the hs_codes_* lists named in ``config["unctad"]["active_hs_code_lists"]`` into a set of
    integer HS4 codes. This is the single source of truth for which HS codes the per-chapter
    transport-cost filters keep.

    Parameters:
    -----------
    config : dict
        Configuration loaded from YAML

    Returns:
    --------
    set[int]
        Union of the active named keep-lists as integer codes (empty set if unconfigured)
    """
    unctad = config.get("unctad", {}) if config else {}
    active_lists = unctad.get("active_hs_code_lists", [])
    codes = set()
    for list_name in active_lists:
        codes.update(int(hs) for hs in unctad.get(list_name, []))
    return codes


def get_all_hs4_codes(config):
    """
    Broad HS4 keep-list: union of ALL unctad.hs_codes_* lists.

    Used by the expensive raw-data pre-filters (A_3a UNCTAD, A_3a OECD bulk) so they capture the
    full universe of defined materials and need not be re-run when the active set is toggled.

    Parameters:
    -----------
    config : dict
        Configuration loaded from YAML

    Returns:
    --------
    set[int]
        Union of every hs_codes_* list as integer codes (empty set if unconfigured)
    """
    unctad = config.get("unctad", {}) if config else {}
    codes = set()
    for key, value in unctad.items():
        if key.startswith("hs_codes_") and isinstance(value, list):
            codes.update(int(hs) for hs in value if isinstance(hs, (int, str)))
    return codes


def get_all_hs2_codes(config):
    """
    Broad HS2 keep-list: the 2-digit prefixes of every unctad.hs_codes_* code.

    Companion to get_all_hs4_codes for pre-filters that match on either HS4 or HS2 (e.g. A_3a
    UNCTAD).

    Parameters:
    -----------
    config : dict
        Configuration loaded from YAML

    Returns:
    --------
    set[str]
        Union of 2-character HS2 prefixes as strings (empty set if unconfigured)
    """
    unctad = config.get("unctad", {}) if config else {}
    codes = set()
    for key, value in unctad.items():
        if key.startswith("hs_codes_") and isinstance(value, list):
            codes.update(str(hs)[:2] for hs in value if isinstance(hs, (int, str)))
    return codes


def get_config():
    """
    Global config loader (convenience function).
    Loads config.yaml once and caches it.

    Returns:
    --------
    dict
        Cached configuration
    """
    if not hasattr(get_config, "_cached_config"):
        get_config._cached_config = load_config()
    return get_config._cached_config


# ======================================================================================
# SECTION 1: REGION MAPPING & LOOKUP FUNCTIONS
# ======================================================================================
# Functions for loading, mapping, and looking up regional/country data


def load_and_clean_region_map(map_path):
    """
    Loads the region mapping CSV, handles fallbacks, and returns a clean DF.
    Preserves all additional region columns configured in config.yaml (e.g., ATLAS_CODE).
    """
    map_path = Path(map_path)

    # Load config to get additional region columns
    config = get_config()
    additional_region_columns = config.get("additional_region_columns", {})
    additional_src_cols = list(additional_region_columns.keys())

    # Prefer a JSON cache for fast loading if present (same name, .json)
    json_path = map_path.with_suffix(".json")
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as jf:
                data = json.load(jf)
            df = (
                pd.DataFrame.from_dict(data, orient="index")
                .reset_index()
                .rename(columns={"index": "unm49"})
            )
            df["unm49"] = df["unm49"].astype(str).str.zfill(3)
            print(f"Loaded region mapping from JSON cache: {json_path}")
            # Return all columns including name_* and additional region columns
            keep_cols = ["unm49", "iso3", "RegionCode"] + [
                c for c in df.columns if c.startswith("name_") or c in additional_src_cols
            ]
            return df[keep_cols].drop_duplicates(subset=["unm49"])
        except Exception as e:
            print(f"Failed to load JSON region map {json_path}, falling back to CSV: {e}")

    # Fallback: read CSV and apply existing stacking logic
    df_countries = pd.read_csv(map_path, sep=None, engine="python")
    # Normalize UNM49 to 3-digit string
    df_countries["unm49"] = df_countries["unm49"].astype(str).str.zfill(3)

    # Handle Fallbacks (append fallback rows to the main dataframe)
    has_fallback_rows = (
        "unm49_fallback" in df_countries.columns and df_countries["unm49_fallback"].notna().any()
    )
    if has_fallback_rows:
        df_fallback = df_countries[df_countries["unm49_fallback"].notna()].copy()
        df_fallback["unm49"] = df_fallback["unm49_fallback"].astype(int).astype(str).str.zfill(3)
        df_final = pd.concat([df_countries, df_fallback], ignore_index=True)
    else:
        df_final = df_countries

    # Return with name columns preserved for alias mapping
    # Include additional region columns to enable multi-scheme mapping
    keep_cols = ["unm49", "iso3", "RegionCode"] + [
        c for c in df_final.columns if c.startswith("name_") or c in additional_src_cols
    ]
    print(f"Loaded region mapping from CSV: {map_path}")
    # Dedup by unm49 (not iso3): a country can legitimately have both its primary unm49 code and
    # a stacked unm49_fallback row pointing at the same iso3/region above, and both must survive
    # for the fallback lookup to work. Matches the JSON-cache path's dedup subset above.
    return df_final[keep_cols].drop_duplicates(subset=["unm49"])


def validate_remind_regions(regions, region_map, region_col="RegionCode", label="MFA"):
    """
    Check that H12-resolution data only holds REMIND regions of the region mapping.

    Used when steel_mfa.region_resolution is 'H12', so ISO3 data run with the H12
    setting fails instead of passing through silently.

    Args:
        regions: Iterable of (upper-case) region codes found in the data
        region_map: Path to the region mapping CSV
        region_col: REMIND region column of the mapping (default "RegionCode")
        label: Name of the data in the error message
    """
    df_regions = load_and_clean_region_map(region_map)
    remind_regions = set(df_regions[region_col].dropna().astype(str).str.strip().str.upper())
    unexpected = sorted(set(regions) - remind_regions)
    if unexpected:
        raise ValueError(
            f"{len(unexpected)} {label} regions are not REMIND regions of the region "
            f"mapping: {unexpected[:20]}{' ...' if len(unexpected) > 20 else ''}. "
            "steel_mfa.region_resolution is 'H12', but the MFA data looks like it "
            "is at a different (e.g. ISO3) resolution; set "
            "steel_mfa.region_resolution: iso3 or use H12 MFA data."
        )


def create_region_alias_map(region_df, clean_names=True):
    """
    Create a melted region alias mapping from region DataFrame.
    Converts wide format (name_1, name_2, ...) to long format with (country, iso3, RegionCode, ...).
    Optionally cleans country names using clean_string().

    Includes all columns from the region dataframe except the name_* columns,
    which are melted into the 'country' column.

    Parameters:
    -----------
    region_df : pd.DataFrame
        Region mapping dataframe with columns: iso3, RegionCode, [ATLAS_CODE, ...], name_1, name_2, ..., name_N
    clean_names : bool
        If True, apply clean_string() to country names.

    Returns:
    --------
    pd.DataFrame
        Long-format alias map with columns: [all non-name columns], variable, country
    """
    name_cols = [f"name_{i}" for i in range(1, 7)]
    name_cols = [c for c in name_cols if c in region_df.columns]

    # Include all non-name columns as id_cols (iso3, RegionCode, ATLAS_CODE, etc.)
    id_cols = [c for c in region_df.columns if not c.startswith("name_")]

    alias_map = (
        region_df[id_cols + name_cols]
        .melt(id_vars=id_cols, value_vars=name_cols, value_name="country")
        .dropna(subset=["country"])
    )

    if clean_names:
        alias_map["country"] = alias_map["country"].apply(clean_string)

    return alias_map


def create_unm49_to_region_dict(region_df):
    """
    Creates a fast lookup dictionary {unm49_string: (iso3, RegionCode)}
    from the cleaned region dataframe.
    """
    lookup = {}

    # Iterate over the dataframe to build the dict
    for _, row in region_df.iterrows():
        # Main UNM49 code
        if pd.notna(row.get("unm49")):
            lookup[row["unm49"]] = (row["iso3"], row["RegionCode"])

    # Handle the specific fallback logic (checking rows where fallback exists)
    # The 'load_and_clean_region_map' function already stacks fallbacks,
    # so simply iterating the result is usually enough.
    # However, if your CSV has fallbacks in the same row that weren't stacked:
    if "unm49_fallback" in region_df.columns:
        fallback_rows = region_df[region_df["unm49_fallback"].notna()]
        for _, row in fallback_rows.iterrows():
            code = str(int(float(row["unm49_fallback"]))).zfill(3)
            if code not in lookup:
                lookup[code] = (row["iso3"], row["RegionCode"])

    return lookup


def map_regions_to_trade(trade_df, region_df, region_col="RegionCode"):
    """
    Merge trade data with region mapping for exporter/importer.

    When the region mapping contains both RegionCode and ATLAS_CODE columns,
    this function creates both regular region columns AND atlas_region columns.

    Parameters:
    -----------
    trade_df : pd.DataFrame
        Trade dataframe containing exporter/importer columns `i` and `j`.
    region_df : pd.DataFrame
        Region mapping dataframe containing `unm49`, `iso3`, and region columns.
    region_col : str, optional
        Name of the primary region column to use for mapping (default "RegionCode").
        For ATLAS-only mapping, use "ATLAS_CODE".

    Returns:
    --------
    pd.DataFrame
        Trade dataframe with added region columns:
        - exp_iso3, exp_region (from region_col)
        - imp_iso3, imp_region (from region_col)
        - exp_region_atlas, imp_region_atlas (if ATLAS_CODE exists in region_df)
    """
    # Ensure join keys are strings
    trade_df["i"] = trade_df["i"].astype(str).str.zfill(3)
    trade_df["j"] = trade_df["j"].astype(str).str.zfill(3)
    region_df["unm49"] = region_df["unm49"].astype(str).str.zfill(3)
    region_df["iso3"] = region_df["iso3"].astype(str).str.strip().str.upper()

    # Ensure the specified region column exists
    if region_col not in region_df.columns:
        available_cols = [
            c for c in region_df.columns if c not in ["unm49", "iso3", "unm49_fallback"]
        ]
        raise ValueError(
            f"Region column '{region_col}' not found in region mapping. Available: {available_cols}"
        )

    # Load config to get additional region columns
    config = get_config()
    additional_region_columns = config.get("additional_region_columns", {})

    # Check which additional columns exist in the region mapping
    existing_additional_cols = [
        src_col for src_col in additional_region_columns.keys() if src_col in region_df.columns
    ]

    # Create minimal dataframe for regular region merge (without additional columns)
    region_regular = region_df[["unm49", "iso3", region_col]]

    # First merge: regular regions from region_col
    trade_df = trade_df.merge(
        region_regular.rename(columns={"unm49": "i", "iso3": "exp_iso3", region_col: "exp_region"}),
        on="i",
        how="left",
    )

    trade_df = trade_df.merge(
        region_regular.rename(columns={"unm49": "j", "iso3": "imp_iso3", region_col: "imp_region"}),
        on="j",
        how="left",
    )

    # Additional merges: for each additional region column, create exp/imp region columns
    for src_col in existing_additional_cols:
        suffix = additional_region_columns[src_col]

        # Create minimal dataframe for this specific additional column
        region_additional = region_df[["unm49", src_col]]

        # Merge exporter
        trade_df = trade_df.merge(
            region_additional.rename(columns={"unm49": "i", src_col: f"exp_region_{suffix}"}),
            on="i",
            how="left",
        )

        # Merge importer
        trade_df = trade_df.merge(
            region_additional.rename(columns={"unm49": "j", src_col: f"imp_region_{suffix}"}),
            on="j",
            how="left",
        )

    return trade_df


def expand_regions_via_mapping(df, mapping, coarse_col, fine_col, how="left"):
    """Broadcast rows keyed by a coarse region code to a finer region code via a many-to-one mapping."""
    map_df = pd.DataFrame({fine_col: list(mapping.keys()), coarse_col: list(mapping.values())})
    return map_df.merge(df, on=coarse_col, how=how)


def iso3_to_region(trade_df, region_df, region_col="RegionCode"):
    """
    Direct ISO3-to-region mapping for exporter/importer columns.

    When the region mapping contains both RegionCode and ATLAS_CODE columns,
    this function creates both regular region columns AND atlas_region columns.

    Expects trade_df columns `i` and `j` to already contain ISO3 codes.
    Adds mapped columns: exp_iso3, exp_region, imp_iso3, imp_region.
    If ATLAS_CODE exists: also adds exp_region_atlas, imp_region_atlas.

    Parameters:
    -----------
    trade_df : pd.DataFrame
        Trade dataframe containing exporter/importer columns `i` and `j`.
    region_df : pd.DataFrame
        Region mapping dataframe containing `iso3` and region columns.
    region_col : str, optional
        Name of the primary region column to use for mapping (default "RegionCode").
        For ATLAS-only mapping, use "ATLAS_CODE".

    Returns:
    --------
    pd.DataFrame
        Trade dataframe with added region columns:
        - exp_iso3, exp_region (from region_col)
        - imp_iso3, imp_region (from region_col)
        - exp_region_atlas, imp_region_atlas (if ATLAS_CODE exists in region_df)
    """
    trade_df = trade_df.copy()
    region_df = region_df.copy()

    trade_df["i"] = trade_df["i"].astype(str).str.strip().str.upper()
    trade_df["j"] = trade_df["j"].astype(str).str.strip().str.upper()
    region_df["iso3"] = region_df["iso3"].astype(str).str.strip().str.upper()

    # Ensure the specified region column exists
    if region_col not in region_df.columns:
        available_cols = [
            c for c in region_df.columns if c not in ["iso3", "unm49", "unm49_fallback"]
        ]
        raise ValueError(
            f"Region column '{region_col}' not found in region mapping. Available: {available_cols}"
        )

    # Load config to get additional region columns
    config = get_config()
    additional_region_columns = config.get("additional_region_columns", {})

    # Check which additional columns exist in the region mapping
    existing_additional_cols = [
        src_col for src_col in additional_region_columns.keys() if src_col in region_df.columns
    ]

    # Regular regions from region_col
    region_iso = region_df[["iso3", region_col]].drop_duplicates(subset=["iso3"])

    # Merge Exporter (i -> exp_iso3/exp_region)
    trade_df = trade_df.merge(
        region_iso.rename(columns={"iso3": "exp_iso3", region_col: "exp_region"}),
        left_on="i",
        right_on="exp_iso3",
        how="left",
    )

    # Merge Importer (j -> imp_iso3/imp_region)
    trade_df = trade_df.merge(
        region_iso.rename(columns={"iso3": "imp_iso3", region_col: "imp_region"}),
        left_on="j",
        right_on="imp_iso3",
        how="left",
    )

    # Additional merges: for each additional region column, create exp/imp region columns
    for src_col in existing_additional_cols:
        suffix = additional_region_columns[src_col]

        # Create minimal dataframe for this specific additional column
        region_additional = region_df[["iso3", src_col]].drop_duplicates(subset=["iso3"])

        # Merge Exporter (i -> exp_region_{suffix})
        if src_col in region_additional.columns:
            trade_df = trade_df.merge(
                region_additional.rename(
                    columns={"iso3": f"exp_iso3_{suffix}", src_col: f"exp_region_{suffix}"}
                ),
                left_on="i",
                right_on=f"exp_iso3_{suffix}",
                how="left",
            )

            # Merge Importer (j -> imp_region_{suffix})
            trade_df = trade_df.merge(
                region_additional.rename(
                    columns={"iso3": f"imp_iso3_{suffix}", src_col: f"imp_region_{suffix}"}
                ),
                left_on="j",
                right_on=f"imp_iso3_{suffix}",
                how="left",
            )

            # Drop temporary iso3 columns from additional merges
            trade_df = trade_df.drop(
                columns=[f"exp_iso3_{suffix}", f"imp_iso3_{suffix}"], errors="ignore"
            )

    return trade_df


def read_mapping_csv(map_path, encodings=None):
    """
    Read mapping CSV with fallback encodings.

    Parameters:
    -----------
    map_path : str or Path
        Path to mapping CSV
    encodings : list, optional
        List of encodings to try. Default: ['utf-8', 'cp1252', 'iso-8859-1']

    Returns:
    --------
    pd.DataFrame
        Mapping dataframe
    """
    if encodings is None:
        encodings = ["utf-8", "cp1252", "iso-8859-1"]

    for enc in encodings:
        try:
            return pd.read_csv(map_path, encoding=enc)
        except Exception:
            continue

    # Last resort: try with default separator detection
    return pd.read_csv(map_path, sep=None, engine="python")


# ======================================================================================
# SECTION 2: GENERAL UTILITY FUNCTIONS
# ======================================================================================
# Core data processing and I/O utilities used across multiple pipelines


def clean_string(val):
    """
    Normalize string values by removing non-breaking spaces, stripping,
    and collapsing multiple whitespace.
    """
    if pd.isna(val):
        return val
    s = str(val).replace("\xa0", " ").strip()
    s = np_char.replace(s, r"\s+", " ")
    return s


def filter_year_columns(df, start_year=None):
    """
    Identify year columns in a dataframe (columns with numeric names).
    Filter by start_year if provided.
    Returns sorted list of integer year values.
    """
    year_cols = [
        c for c in df.columns if isinstance(c, int) or (isinstance(c, str) and c.isdigit())
    ]
    year_cols = [int(c) for c in year_cols]
    year_cols = sorted(year_cols)
    if start_year is not None:
        year_cols = [y for y in year_cols if y >= start_year]
    return year_cols


def melt_to_long_format(df, year_cols, id_vars, value_var_name="value", year_var_name="year"):
    """
    Melt a wide-format dataframe (with year columns) to long format.

    Parameters:
    -----------
    df : pd.DataFrame
        Input dataframe with year columns
    year_cols : list
        List of year column names/indices to melt
    id_vars : list
        Columns to use as identifier variables
    value_var_name : str
        Name for the value column in output
    year_var_name : str
        Name for the year column in output

    Returns:
    --------
    pd.DataFrame
        Long-format dataframe
    """
    df_long = df.melt(
        id_vars=id_vars, value_vars=year_cols, var_name=year_var_name, value_name=value_var_name
    )

    # Convert year to int if possible
    if pd.api.types.is_numeric_dtype(df_long[year_var_name]):
        df_long[year_var_name] = df_long[year_var_name].astype(int)

    return df_long


def read_excel_with_header(file_path, header_keyword="Country"):
    """
    Read an Excel file, find header row containing `header_keyword`, return df.
    Useful for Excel files where the actual header is not on the first row.
    """
    ws_df = pd.read_excel(file_path, header=None)
    header_idx = ws_df[ws_df.eq(header_keyword).any(axis=1)].index[0]
    df = pd.read_excel(file_path, header=header_idx)
    return df


# ======================================================================================
# SECTION 3: DOMAIN-SPECIFIC PROCESSING FUNCTIONS
# ======================================================================================
# Specialized utilities used by specific pipeline modules


def categorize_steel_products_ws(df, hs_col="k"):
    """
    Applies WorldSteel product mapping from config.yaml to the dataframe.
    Maps six-digit HS6 codes to WorldSteel product categories.
    Assigns BOTH individual and composite categories: each code gets all relevant categories.
    Optimized: Creates a lookup dictionary for O(1) access.
    Used by: Trade processing scripts that need WorldSteel-specific categorization.

    NOTE: Now reads from config.yaml (not definitions.py) to ensure all updated categories are used.
    """
    # Work on a copy
    df = df.copy()

    # Load config from YAML (single source of truth)
    config = get_config()

    # Build lookup dicts mapping codes to LISTS of categories.
    # This allows each code to have multiple categories (individual + composite).
    hs6_lookup = {}
    hs2_lookup = {}
    # Products contain actual definitions + composites expanded by load_config().
    # Merge steel (worldsteel_*) and plastics (plastics_*) maps so a single pass
    # tags each code with all applicable individual + composite categories.
    all_products = {**config.get("worldsteel_products", {}), **config.get("plastics_materials", {})}
    individual_refs = {
        **config.get("hs_to_worldsteel_map", {}).get("individual", {}),
        **config.get("hs_to_plastics_map", {}).get("individual", {}),
    }
    composite_refs = {
        **config.get("hs_to_worldsteel_map", {}).get("composite", {}),
        **config.get("hs_to_plastics_map", {}).get("composite", {}),
    }

    def _add_refs(refs):
        """Tag each product's HS6/HS2 codes with its category ref_key (multi-tag)."""
        for ref_key, category_name in refs.items():
            if category_name not in all_products:
                continue
            for code in all_products[category_name]:
                try:
                    code_int = int(code)
                except (ValueError, TypeError):
                    continue
                if code_int > 9999:  # HS6 code
                    hs6_lookup.setdefault(code_int, []).append(ref_key)
                else:  # HS2 code
                    hs2_lookup.setdefault(code_int, []).append(ref_key)

    # 1. Individual products (per-polymer / per-steel-product), then
    # 2. Composite categories (ADD to existing lists, don't overwrite)
    _add_refs(individual_refs)
    _add_refs(composite_refs)

    # Parse input codes directly as provided in the source data.
    k_num = pd.to_numeric(df[hs_col], errors="coerce")

    # Create temporary column for category lists.
    # Unmatched codes are routed into chapter-specific fallbacks where possible.
    categories_list = [["other"]] * len(df)

    def _fallback_category_from_code(code_int):
        """Return chapter-specific fallback category for unmatched HS2/HS6 codes."""
        if 10 <= code_int <= 99:
            hs2_code = code_int
        elif 100000 <= code_int <= 999999:
            hs2_code = code_int // 10000
        else:
            return "other"

        return f"other_HS{hs2_code}"

    # Match HS2 and HS6 codes directly, no HS4 fallback/override path.
    k_int = k_num.dropna().astype(int)
    for idx, code in k_int.items():
        if 10 <= code <= 99 and code in hs2_lookup:
            categories_list[idx] = hs2_lookup[code]
        elif 100000 <= code <= 999999 and code in hs6_lookup:
            categories_list[idx] = hs6_lookup[code]
        else:
            categories_list[idx] = [_fallback_category_from_code(code)]

    # Assign the built list to the DataFrame
    df["_categories"] = categories_list

    # Explode: create one row per category (so each row has ONE category)
    # This allows the same trade flow to appear in multiple category aggregations
    df = df.explode("_categories", ignore_index=False)
    df["category"] = df["_categories"]
    df = df.drop(columns=["_categories"])

    return df


# --- A_3a (UNCTAD filtering) ---
def map_unctad_chunk(chunk, lookup_dict, col_name):
    """
    Maps a specific column (Origin or Destination) in an UNCTAD chunk
    to ISO3 and Region using the lookup dictionary.
    Returns the chunk with new columns added.
    Used by: A_3a_UNCTAD_filtering.py
    """
    # 1. Normalize column (Zero-pad to 3 digits)
    chunk[col_name] = chunk[col_name].astype(str).str.zfill(3)

    # 2. Map values
    # Returns a list of tuples: [(ISO3, Region), (ISO3, Region), ...]
    mapped_values = chunk[col_name].map(lambda x: lookup_dict.get(x, ("UNKNOWN", "UNKNOWN")))

    # 3. Create DataFrame from the list of tuples
    new_cols = pd.DataFrame(
        mapped_values.tolist(),
        columns=[f"{col_name}_ISO3", f"{col_name}_Region"],
        index=chunk.index,
    )

    # 4. Concatenate (Insert next to original column)
    col_idx = chunk.columns.get_loc(col_name)
    chunk = pd.concat(
        [chunk.iloc[:, : col_idx + 1], new_cols, chunk.iloc[:, col_idx + 1 :]], axis=1
    )

    return chunk


# --- A_4 (WorldSteel production data) ---
def _find_supported_usd_year(requested_year, min_year=1800):
    """
    Find the nearest supported USD year at or before requested_year.
    Returns None when no supported earlier year is found.
    """
    if pd.isna(requested_year):
        return None

    try:
        year = int(requested_year)
    except (TypeError, ValueError):
        return None

    for candidate in range(year, min_year - 1, -1):
        try:
            Q(f"USD_{candidate}")
            return candidate
        except Exception:
            continue

    return None


def add_constant_usd_column(df, year_col, value_col, target_year):
    """
    Vectorized USD conversion using cet_units.
    Calculates the deflator for each unique year once, then maps it.
    Used by: A_4_WorldSteel_Steel_Production_data_processing.py
    """
    unique_years = df[year_col].unique()
    conversion_factors = {}
    fallback_cache = {}
    target_supported_year = _find_supported_usd_year(target_year)

    if target_supported_year is None:
        print(
            f"Warning: No supported USD year found at/before target year {target_year}. "
            f"{value_col}_CONST_{target_year} will be NaN."
        )
        new_col_name = f"{value_col}_CONST_{target_year}"
        df[new_col_name] = np.nan
        return df

    print("Calculating USD conversion factors...")
    for y in unique_years:
        supported_year = fallback_cache.get(y)
        if y not in fallback_cache:
            supported_year = _find_supported_usd_year(y)
            fallback_cache[y] = supported_year

        if supported_year is None:
            conversion_factors[y] = np.nan
            print(
                f"Warning: No supported USD year found at/before {y}. "
                f"Leaving {value_col}_CONST_{target_year} blank for those rows."
            )
            continue

        try:
            # Get factor: 1 USD_supported_year = X USD_target_supported_year
            factor = Q(f"USD_{supported_year}").to(f"USD_{target_supported_year}").m
        except Exception:
            factor = np.nan

        conversion_factors[y] = factor

        if supported_year != int(y):
            print(
                f"Info: USD_{y} unavailable, using USD_{supported_year} for "
                f"{value_col} conversion."
            )

    # Map factors to the dataframe
    df["deflator"] = df[year_col].map(conversion_factors)

    new_col_name = f"{value_col}_CONST_{target_year}"
    df[new_col_name] = df[value_col] * df["deflator"]

    return df.drop(columns=["deflator"])


def add_current_usd_column_from_constant(
    df, year_col, value_col_const, constant_year, output_col=None
):
    """
    Convert constant-USD values to current-USD values using row-specific years.

    Parameters:
    -----------
    df : pd.DataFrame
        Input dataframe
    year_col : str
        Column containing the target current year for each row
    value_col_const : str
        Column with values expressed in USD_constant_year
    constant_year : int
        Base year of the constant-USD values (e.g. 2017 for USD_2017)
    output_col : str, optional
        Name of output column. If None, defaults to f"{value_col_const}_CURR"

    Returns:
    --------
    pd.DataFrame
        Dataframe with additional current-USD column
    """
    unique_years = df[year_col].unique()
    conversion_factors = {}
    fallback_cache = {}
    const_supported_year = _find_supported_usd_year(constant_year)

    if const_supported_year is None:
        print(
            f"Warning: No supported USD year found at/before constant year {constant_year}. "
            "Current-USD output will be NaN."
        )
        if output_col is None:
            output_col = f"{value_col_const}_CURR"
        df[output_col] = np.nan
        return df

    print("Calculating constant-to-current USD conversion factors...")
    for y in unique_years:
        supported_year = fallback_cache.get(y)
        if y not in fallback_cache:
            supported_year = _find_supported_usd_year(y)
            fallback_cache[y] = supported_year

        if supported_year is None:
            conversion_factors[y] = np.nan
            print(
                f"Warning: No supported USD year found at/before {y}. "
                "Leaving current-USD values blank for those rows."
            )
            continue

        try:
            # Convert from supported constant year to each row's supported current year.
            factor = Q(f"USD_{const_supported_year}").to(f"USD_{supported_year}").m
        except Exception:
            factor = np.nan

        conversion_factors[y] = factor

        if supported_year != int(y):
            print(
                f"Info: USD_{y} unavailable, using USD_{supported_year} for "
                "current-USD reconstruction."
            )

    df["inflator"] = df[year_col].map(conversion_factors)

    if output_col is None:
        output_col = f"{value_col_const}_CURR"

    df[output_col] = df[value_col_const] * df["inflator"]

    return df.drop(columns=["inflator"])


# --- Currency conversion (USD -> EUR via cet_units) ---
def _find_supported_currency_year(prefix, requested_year, min_year=1800):
    """
    Find the nearest supported <prefix>_<year> cet_units currency at or before requested_year.
    Generalizes _find_supported_usd_year to any cet_units currency prefix (USD, EUR, ...).
    """
    if pd.isna(requested_year):
        return None

    try:
        year = int(requested_year)
    except (TypeError, ValueError):
        return None

    for candidate in range(year, min_year - 1, -1):
        try:
            Q(f"{prefix}_{candidate}")
            return candidate
        except Exception:
            continue

    return None


def add_eur_column(df, year_col, value_col, output_col=None, fallback_rates=None):
    """
    Vectorized USD -> EUR conversion using cet_units.

    Converts value_col (assumed to be nominal USD for the row's own year) to nominal EUR of
    that same year -- a same-year currency conversion, not a deflation to a constant base year.
    Calculates the conversion factor for each unique year once, then maps it.

    fallback_rates: optional {year: EUR_per_USD} dict of manually curated nominal exchange
    rates, consulted only for an exact year when cet_units has no USD_<year>/EUR_<year> defined
    for that year or any earlier one (e.g. pre-1999 years, before cet_units' EUR series starts).
    Unlike the cet_units lookup above, this is an exact-year match -- no nearest-year search --
    since these are one-off manually sourced rates, not a systematic series.
    """
    if output_col is None:
        output_col = f"{value_col}_EUR"
    if fallback_rates is None:
        fallback_rates = {}

    unique_years = df[year_col].unique()
    conversion_factors = {}
    usd_fallback_cache = {}
    eur_fallback_cache = {}

    print("Calculating USD->EUR conversion factors...")
    for y in unique_years:
        usd_year = usd_fallback_cache.get(y)
        if y not in usd_fallback_cache:
            usd_year = _find_supported_currency_year("USD", y)
            usd_fallback_cache[y] = usd_year

        eur_year = eur_fallback_cache.get(y)
        if y not in eur_fallback_cache:
            eur_year = _find_supported_currency_year("EUR", y)
            eur_fallback_cache[y] = eur_year

        if usd_year is None or eur_year is None:
            manual_rate = fallback_rates.get(int(y)) if not pd.isna(y) else None
            if manual_rate is not None:
                conversion_factors[y] = manual_rate
                print(
                    f"Info: No cet_units USD/EUR year found for {y}; using configured "
                    f"fallback rate {manual_rate} EUR/USD for {value_col} conversion."
                )
            else:
                conversion_factors[y] = np.nan
                print(
                    f"Warning: No supported USD/EUR year found at/before {y}. "
                    f"Leaving {output_col} blank for those rows."
                )
            continue

        try:
            factor = Q(f"USD_{usd_year}").to(f"EUR_{eur_year}").m
        except Exception:
            factor = np.nan

        conversion_factors[y] = factor

        if usd_year != int(y) or eur_year != int(y):
            print(
                f"Info: USD_{y}/EUR_{y} unavailable, using USD_{usd_year}/EUR_{eur_year} for "
                f"{value_col} conversion."
            )

    df["_usd_to_eur_factor"] = df[year_col].map(conversion_factors)
    df[output_col] = df[value_col] * df["_usd_to_eur_factor"]

    return df.drop(columns=["_usd_to_eur_factor"])
