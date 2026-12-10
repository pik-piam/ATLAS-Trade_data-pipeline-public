"""
A_3d2_cross_country_correction: HS6-level (group_col="k") outlier correction of the merged
BACI trade flows.

p_ratio_t/p_ratio_c dual confirmation replaces A_3d2's Pass-1 screen: a row is a candidate only if
its price deviates from its own history (p_ratio_t) AND from what other countries paid/charged for
the same product in the same year (p_ratio_c, see cross_country_price_reference.py). Candidates are
then classified by A_3d2_outlier_correction._classify_candidates() unchanged, and a post-classify
gate demotes rows that don't clear both ratios plus the reference-country minimum.
"""

import sys
import os
from pathlib import Path
import pandas as pd
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import config.definitions as defs
from src.pre_processing.cross_country_price_reference import compute_p_ratio_c
from src.pre_processing.A_3d1_manual_review_correction import apply_manual_reviews_to_df
from src.pre_processing.A_3d2_outlier_correction import (
    CANDIDATE_COLUMNS,
    DEFAULT_OUTLIER_CONFIG,
    _classify_candidates,
    _compute_series_candidates,
    _load_hs_chapter_history,
    apply_corrections_to_year,
)

# --- PATH SETUP END ---

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)

DEFAULT_CROSS_COUNTRY_CONFIG = CONFIG.get("outlier_correction_cross_country_A3d", {})

CORRECTED_FILENAME_TEMPLATE = (
    "A_3d2_cross_country_corrected_bilateral_trade_iso3_HS{hs_chapter}_Y{year}.parquet"
)
AUDIT_FILENAME_TEMPLATE = "A_3d2_cross_country_audit_log_HS{hs_chapter}.parquet"

AUDIT_COLUMNS = CANDIDATE_COLUMNS + [
    "bucket",
    "corrected",
    "q_corrected",
    "v_corrected",
    "reason_not_corrected",
    "p_ratio_c",
    "reference_countries",
]


def _apply_cross_country_gate(audit_df, candidates_with_pc, cross_country_config):
    """Demote candidates that do not clear both p_ratio_t and p_ratio_c thresholds or lack the
    minimum number of reference countries."""
    df = audit_df.copy()
    df["p_ratio_c"] = candidates_with_pc["p_ratio_c"].values
    df["reference_countries"] = candidates_with_pc["reference_countries"].values

    if df.empty:
        return df

    p_ratio_t_threshold = cross_country_config["p_ratio_t_threshold"]
    p_ratio_c_threshold = cross_country_config["p_ratio_c_threshold"]
    min_reference_countries = cross_country_config["min_reference_countries"]

    corrected = df["corrected"]
    insufficient_countries = corrected & (df["reference_countries"] < min_reference_countries)
    below_p_ratio_c = corrected & ~insufficient_countries & (df["p_ratio_c"] <= p_ratio_c_threshold)
    below_p_ratio_t = (
        corrected
        & ~insufficient_countries
        & ~below_p_ratio_c
        & (df["price_ratio"] <= p_ratio_t_threshold)
    )

    for mask, reason in [
        (insufficient_countries, "insufficient_reference_countries"),
        (below_p_ratio_c, "p_ratio_c_below_threshold"),
        (below_p_ratio_t, "p_ratio_t_below_threshold"),
    ]:
        df.loc[mask, "corrected"] = False
        df.loc[mask, "q_corrected"] = df.loc[mask, "q_raw"]
        df.loc[mask, "v_corrected"] = df.loc[mask, "v_raw"]
        df.loc[mask, "reason_not_corrected"] = reason

    return df


def _build_audit_log_from_df(df_hist, hs_chapter, outlier_config, cross_country_config):
    """
    Core detection logic, factored out of build_audit_log so callers that need to fold
    in manual-review overrides first (see correct_outliers_for_hs_chapter's
    manual_review_csv_path parameter) can reuse the identical detection path on an
    already-loaded (and possibly already-overridden) df_hist, without a second
    _load_hs_chapter_history call.
    """
    detector_config = {
        **outlier_config,
        "price_ratio_threshold": cross_country_config["p_ratio_t_threshold"],
    }
    candidates = _compute_series_candidates(df_hist, hs_chapter, detector_config)

    if candidates.empty:
        return pd.DataFrame(columns=AUDIT_COLUMNS)

    priced_hist = df_hist.copy()
    priced_hist["priceable"] = (
        (priced_hist["q"] > 0)
        & (priced_hist["v"] > 0)
        & priced_hist["q"].notna()
        & priced_hist["v"].notna()
    )
    priced_hist = priced_hist[priced_hist["priceable"]].copy()
    priced_hist["price"] = priced_hist["v"] / priced_hist["q"]

    candidates = candidates.copy()
    candidates["price"] = candidates["v_raw"] / candidates["q_raw"]

    candidates_with_pc = compute_p_ratio_c(
        priced_hist[["k", "year", "exp_iso3", "imp_iso3", "price"]],
        candidates,
        group_col="k",
        min_reference_countries=cross_country_config["min_reference_countries"],
    ).reset_index(drop=True)

    audit_df = _classify_candidates(candidates_with_pc[CANDIDATE_COLUMNS], outlier_config)
    audit_df = _apply_cross_country_gate(audit_df, candidates_with_pc, cross_country_config)

    return audit_df.sort_values(["exp_iso3", "imp_iso3", "k", "year"]).reset_index(drop=True)


def build_audit_log(
    input_dir, hs_chapter, years=None, outlier_config=None, cross_country_config=None
):
    """
    Detect and classify p_ratio_t/p_ratio_c-confirmed outliers for one HS chapter's
    HS6-level series, without writing any corrected trade file. Unchanged signature/
    behavior -- loads its own df_hist from input_dir, no manual-review overrides.
    """
    if outlier_config is None:
        outlier_config = DEFAULT_OUTLIER_CONFIG
    if cross_country_config is None:
        cross_country_config = DEFAULT_CROSS_COUNTRY_CONFIG
    if years is None:
        years = list(range(defs.START_YEAR, defs.END_YEAR + 1))

    df_hist = _load_hs_chapter_history(input_dir, hs_chapter, years=years)
    if df_hist is None:
        return pd.DataFrame(columns=AUDIT_COLUMNS)

    return _build_audit_log_from_df(df_hist, hs_chapter, outlier_config, cross_country_config)


def correct_outliers_for_hs_chapter(
    input_dir,
    output_dir,
    hs_chapter,
    years=None,
    outlier_config=None,
    cross_country_config=None,
    manual_review_csv_path=None,
):
    """
    Detect and correct BACI HS6-level outliers for one HS chapter across all years
    using the p_ratio_t/p_ratio_c dual-confirmation screen, then write corrected
    per-year files (identical schema to A_3d) plus one audit-log parquet.

    If manual_review_csv_path is given, hand-curated q_manual/v_manual overrides from
    that CSV (see A_3d1_manual_review_correction.apply_manual_reviews_to_df) are applied
    in-memory to the loaded history BEFORE detection runs, so automated correction sees
    the manually-corrected values as its baseline. This intentionally does not
    materialize a separate manually-corrected copy of A_3d -- input_dir is always raw
    A_3d_merged_trade, read from disk exactly once per chapter.

    Returns {"corrected_files": [...], "audit_log_file": Path, "n_manual_corrections_applied": int}.
    """
    if outlier_config is None:
        outlier_config = DEFAULT_OUTLIER_CONFIG
    if cross_country_config is None:
        cross_country_config = DEFAULT_CROSS_COUNTRY_CONFIG
    if years is None:
        years = list(range(defs.START_YEAR, defs.END_YEAR + 1))

    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    print(f">>> A_3d2 cross-country correction (HS{hs_chapter})...")

    df_hist = _load_hs_chapter_history(input_dir, hs_chapter, years=years)
    if df_hist is None:
        return {"corrected_files": [], "audit_log_file": None, "n_manual_corrections_applied": 0}

    n_manual_applied = 0
    if manual_review_csv_path is not None:
        df_hist, n_manual_applied = apply_manual_reviews_to_df(
            df_hist, manual_review_csv_path, hs_chapter
        )
        print(f"   Manual overrides applied: {n_manual_applied:,}")

    audit_df = _build_audit_log_from_df(df_hist, hs_chapter, outlier_config, cross_country_config)

    n_corrected = int(audit_df["corrected"].sum()) if len(audit_df) else 0
    print(f"   Candidates flagged: {len(audit_df):,} | auto-corrected: {n_corrected:,}")

    corrected_files = []
    for year in years:
        df_year_raw = df_hist[df_hist["year"] == year].reset_index(drop=True)
        if df_year_raw.empty:
            continue
        df_year_corrected = apply_corrections_to_year(df_year_raw, audit_df, year)
        out_file = output_dir / CORRECTED_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
        df_year_corrected.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")
        corrected_files.append(out_file)

    audit_log_file = output_dir / AUDIT_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter)
    audit_df.to_parquet(audit_log_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved {len(corrected_files)} corrected files + audit log: {audit_log_file}")

    return {
        "corrected_files": corrected_files,
        "audit_log_file": audit_log_file,
        "n_manual_corrections_applied": n_manual_applied,
    }
