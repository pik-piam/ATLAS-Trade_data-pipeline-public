"""
A_3f1_residual_outlier_scan: side-report scan of production, region-aggregated A_3f
files for cells STILL exceeding fixed p_ratio_t/p_ratio_c/materiality thresholds, after
A_3d2/A_3e correction has already run upstream.

Deliberately duplicates A_3f_outlier_scan.py's candidate-building logic through its
compute_p_ratio_c call, per this repo's established per-stage-duplication convention
(reusing _compute_series_candidates/CANDIDATE_COLUMNS/A3F_FILENAME_TEMPLATE by import,
since those are pure/shared-safe helpers) -- only the final flagging function differs:
A_3f_outlier_scan.py flags by population PERCENTILE (for human-review triage), this
module flags by FIXED absolute thresholds (p_ratio_t>100 AND p_ratio_c>100 AND
v_raw>500kUSD AND q_raw>1000 tonnes -- see config.yaml's residual_outlier_scan_A3f
section), independent of the candidate population's own distribution.

Read-only: never writes to data/model_inputs/.
"""

import sys
from pathlib import Path
import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import config.definitions as defs
from src.pre_processing.A_3f_regional_aggregation import get_region_columns
from src.pre_processing.cross_country_price_reference import compute_p_ratio_c
from src.pre_processing.A_3f_outlier_scan import (
    A3F_FILENAME_TEMPLATE,
    CANDIDATE_COLUMNS,
    DEFAULT_OUTLIER_CONFIG,
    _compute_series_candidates,
)

# --- PATH SETUP END ---

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)

DEFAULT_RESIDUAL_CONFIG = CONFIG.get("residual_outlier_scan_A3f", {})

RESIDUAL_FILENAME_TEMPLATE = "A_3f1_residual_outliers_{region_type}.parquet"


def flag_residual_outliers_a3f(candidates_df, residual_config):
    """
    Pure function. candidates_df: pre-rename candidates (still has "price_ratio", not
    yet "p_ratio_t" -- matches A_3f_outlier_scan.flag_percentile_outliers' input shape).
    Flags iff ALL FOUR: price_ratio > p_ratio_t_threshold, p_ratio_c > p_ratio_c_threshold,
    v_raw > v_materiality_floor_usd_thousand, q_raw > q_materiality_floor_tonnes -- fixed
    absolute thresholds, NOT population percentiles.
    """
    out = candidates_df.copy()
    if out.empty:
        out["residual_flagged"] = pd.Series(dtype=bool)
        return out

    p_ratio_t_threshold = residual_config["p_ratio_t_threshold"]
    p_ratio_c_threshold = residual_config["p_ratio_c_threshold"]
    v_floor = residual_config["v_materiality_floor_usd_thousand"]
    q_floor = residual_config["q_materiality_floor_tonnes"]

    out["residual_flagged"] = (
        (out["price_ratio"] > p_ratio_t_threshold)
        & (out["p_ratio_c"] > p_ratio_c_threshold)
        & (out["v_raw"] > v_floor)
        & (out["q_raw"] > q_floor)
    )
    return out


def scan_a3f_residual_outliers(
    model_inputs_dir, region_type, outlier_config=None, residual_config=None
):
    """
    Read the production A_3f file for `region_type`, detect candidates (identical logic
    to A_3f_outlier_scan.scan_a3f_outliers through the compute_p_ratio_c call), flag the
    ones still exceeding fixed thresholds, and return only the flagged rows with
    canonical exp_region/imp_region column names plus a region_type tag.
    """
    if outlier_config is None:
        outlier_config = DEFAULT_OUTLIER_CONFIG
    if residual_config is None:
        residual_config = DEFAULT_RESIDUAL_CONFIG

    model_inputs_dir = Path(model_inputs_dir)
    exp_col, imp_col = get_region_columns(region_type)

    file_path = model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type=region_type)
    if not file_path.exists():
        print(f"   Missing production A_3f file: {file_path}")
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    df = pd.read_parquet(
        file_path, columns=["year", exp_col, imp_col, "category", "q", "v"], engine="pyarrow"
    )

    candidates = _compute_series_candidates(df, [exp_col, imp_col, "category"], outlier_config)
    candidates = candidates.copy()
    candidates["price"] = candidates["v_raw"] / candidates["q_raw"]

    priced = df.copy()
    priced["priceable"] = (
        (priced["q"] > 0) & (priced["v"] > 0) & priced["q"].notna() & priced["v"].notna()
    )
    priced = priced.loc[
        priced["priceable"], [exp_col, imp_col, "category", "year", "q", "v"]
    ].copy()
    priced["price"] = priced["v"] / priced["q"]

    min_reference_countries = residual_config.get("p_ratio_c_min_reference_countries", 10)
    candidates = compute_p_ratio_c(
        priced[["category", "year", exp_col, imp_col, "price"]],
        candidates,
        group_col="category",
        min_reference_countries=min_reference_countries,
        exp_col=exp_col,
        imp_col=imp_col,
    )

    flagged = flag_residual_outliers_a3f(candidates, residual_config)
    flagged = flagged[flagged["residual_flagged"]].drop(columns=["residual_flagged", "price"])
    flagged = flagged.rename(
        columns={exp_col: "exp_region", imp_col: "imp_region", "price_ratio": "p_ratio_t"}
    )
    flagged["region_type"] = region_type

    return flagged[CANDIDATE_COLUMNS].reset_index(drop=True)


def scan_a3f_residual_outliers_all_region_types(
    model_inputs_dir=None, region_types=None, outlier_config=None, residual_config=None
):
    """Union of flagged cells across all configured region_types (default: REMIND + ATLAS)."""
    if model_inputs_dir is None:
        model_inputs_dir = defs.FINAL_OUTPUT
    if residual_config is None:
        residual_config = DEFAULT_RESIDUAL_CONFIG
    if region_types is None:
        region_types = residual_config.get("region_types", ["REMIND", "ATLAS"])

    frames = [
        scan_a3f_residual_outliers(model_inputs_dir, region_type, outlier_config, residual_config)
        for region_type in region_types
    ]
    return (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=CANDIDATE_COLUMNS)
    )
