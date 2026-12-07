"""
A_3e1_residual_outlier_scan: after a_3e_categorisation is rebuilt from A_3d2-corrected
data, scan the resulting production A_3e for rows that STILL look like outliers,
regardless of why they weren't auto-corrected (both_move, other, insufficient
reference points/countries, excluded run length, etc.). Pure side report -- never
writes to data/processed_data/A_3e_categorised_trade/.

Reuses A_3e2_cross_country_correction.build_audit_log() UNCHANGED for candidate
detection (every Pass-1-screened row carries its own price_ratio [p_ratio_t],
p_ratio_c, v_raw, q_raw regardless of its final corrected/reason_not_corrected
outcome). Adds one new AND-gate on top, independent of corrected/bucket: flagged iff
price_ratio > p_ratio_t_threshold AND p_ratio_c > p_ratio_c_threshold AND
v_raw > v_materiality_floor_usd_thousand AND q_raw > q_materiality_floor_tonnes --
see config.yaml's residual_outlier_scan_A3e section.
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
from src.pre_processing.A_3e2_cross_country_correction import (
    DEFAULT_CROSS_COUNTRY_CONFIG,
    DEFAULT_OUTLIER_CONFIG,
    build_audit_log,
)

# --- PATH SETUP END ---

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)

DEFAULT_RESIDUAL_CONFIG = CONFIG.get("residual_outlier_scan_A3e", {})

RESIDUAL_FILENAME_TEMPLATE = "A_3e1_residual_outliers_HS{hs_chapter}.parquet"


def flag_residual_outliers(audit_df, residual_config):
    """
    Pure function, no I/O. audit_df: output of A_3e2_cross_country_correction.build_audit_log
    (every Pass-1-screened row, regardless of corrected/reason_not_corrected). Flags a
    row iff ALL FOUR: price_ratio (p_ratio_t) > p_ratio_t_threshold, p_ratio_c >
    p_ratio_c_threshold, v_raw > v_materiality_floor_usd_thousand, q_raw >
    q_materiality_floor_tonnes. NaN comparisons (e.g. p_ratio_c undefined for
    insufficient reference countries) evaluate to False, correctly excluding those rows.
    """
    out = audit_df.copy()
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


def scan_residual_outliers_for_hs_chapter(
    input_dir,
    output_dir,
    hs_chapter,
    years=None,
    outlier_config=None,
    cross_country_config=None,
    residual_config=None,
):
    """
    Scan production A_3e (input_dir, e.g. data/processed_data/A_3e_categorised_trade)
    for one HS chapter and write just the still-flagged rows to output_dir as
    A_3e1_residual_outliers_HS{hs_chapter}.parquet. Never modifies input_dir.

    Returns {"flagged_file": Path, "n_flagged": int}.
    """
    if outlier_config is None:
        outlier_config = DEFAULT_OUTLIER_CONFIG
    if cross_country_config is None:
        cross_country_config = DEFAULT_CROSS_COUNTRY_CONFIG
    if residual_config is None:
        residual_config = DEFAULT_RESIDUAL_CONFIG
    if years is None:
        years = list(range(defs.START_YEAR, defs.END_YEAR + 1))

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f">>> A_3e1 residual-outlier scan (HS{hs_chapter})...")

    audit_df = build_audit_log(
        input_dir,
        hs_chapter,
        years=years,
        outlier_config=outlier_config,
        cross_country_config=cross_country_config,
    )
    flagged_df = flag_residual_outliers(audit_df, residual_config)
    flagged_df = (
        flagged_df[flagged_df["residual_flagged"]]
        .drop(columns=["residual_flagged"])
        .reset_index(drop=True)
    )

    n_flagged = len(flagged_df)
    print(f"   Residual outliers flagged: {n_flagged:,}")

    flagged_file = output_dir / RESIDUAL_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter)
    flagged_df.to_parquet(flagged_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved: {flagged_file}")

    return {"flagged_file": flagged_file, "n_flagged": n_flagged}
