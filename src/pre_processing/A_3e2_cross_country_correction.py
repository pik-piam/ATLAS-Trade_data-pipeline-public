"""
A_3e2_cross_country_correction: A_3e2's core candidate screen redesigned around
p_ratio_t (temporal -- today's existing price_ratio, unchanged) and p_ratio_c
(cross-country -- new, see cross_country_price_reference.py), per the confirmed
design: "only when trade flows are above both should they be flagged as an outlier."

A row becomes a Pass-1 candidate only if its cheap, whole-series-median p_ratio_t
exceeds `p_ratio_t_threshold` (this REPLACES A_3e2_outlier_correction's existing
Pass-1 screen, which used a single `price_ratio > price_ratio_threshold` test at a
lower bar) -- reusing A_3e2_outlier_correction._compute_series_candidates() UNCHANGED
by simply calling it with price_ratio_threshold overridden to p_ratio_t_threshold.
Bucket classification, clean-band, materiality floor, neighbor/history gates and
run-length exclusion are then applied via A_3e2_outlier_correction._classify_candidates()
UNCHANGED (using the ORIGINAL outlier_correction config -- that threshold is an
independent concern: how extreme q_ratio/v_ratio must be to call a field THE culprit,
not whether the row is a candidate at all).

Finally, a new post-classify gate (same pattern as A_3e2_percentile_gate's
demotion logic) requires any row _classify_candidates already marked corrected=True
to ALSO clear: refined p_ratio_t > p_ratio_t_threshold, p_ratio_c > p_ratio_c_threshold,
and reference_countries >= min_reference_countries -- demoting it with a specific
reason otherwise. Every Pass-1-screened row still appears in the audit log with a
reason, matching this pipeline's transparency convention throughout.

Neither A_3e2_outlier_correction.py nor A_3d2_outlier_correction.py is modified by
this module.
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
from src.pre_processing.A_3e2_outlier_correction import (
    A3E_FILENAME_TEMPLATE,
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

DEFAULT_CROSS_COUNTRY_CONFIG = CONFIG.get("outlier_correction_cross_country_A3e", {})

CORRECTED_FILENAME_TEMPLATE = (
    "A_3e2_cross_country_corrected_categorised_trade_iso3_HS{hs_chapter}_Y{year}.parquet"
)
AUDIT_FILENAME_TEMPLATE = "A_3e2_cross_country_audit_log_HS{hs_chapter}.parquet"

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
    """
    Post-classify demotion (same pattern as A_3e2_percentile_gate._apply_percentile_gate):
    among rows _classify_candidates already marked corrected=True, further require
    refined price_ratio (p_ratio_t) and p_ratio_c to both clear their thresholds, with
    enough reference countries. Rows that already failed an existing gate are
    untouched. candidates_with_pc must be row-aligned with audit_df (same order/count
    -- guaranteed since _classify_candidates never reorders or drops rows).
    """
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


def build_audit_log(
    input_dir, hs_chapter, years=None, outlier_config=None, cross_country_config=None
):
    """
    Detect and classify p_ratio_t/p_ratio_c-confirmed outliers for one HS chapter's
    category-level series, without writing any corrected trade file.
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

    # Pass 1 + Pass 2 via the existing, unchanged two-pass detector -- overriding
    # price_ratio_threshold to p_ratio_t_threshold is what "replaces Pass-1" means
    # here: the cheap screen and the refined value both now use the new, stricter bar.
    detector_config = {
        **outlier_config,
        "price_ratio_threshold": cross_country_config["p_ratio_t_threshold"],
    }
    candidates = _compute_series_candidates(df_hist, hs_chapter, detector_config)

    if candidates.empty:
        return pd.DataFrame(columns=AUDIT_COLUMNS)

    # p_ratio_c needs the FULL, unfiltered priced history as its reference pool --
    # never just the (much smaller) candidate set. See cross_country_price_reference.py.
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
        priced_hist[["category", "year", "exp_iso3", "imp_iso3", "price"]],
        candidates,
        group_col="category",
        min_reference_countries=cross_country_config["min_reference_countries"],
    ).reset_index(drop=True)

    audit_df = _classify_candidates(candidates_with_pc[CANDIDATE_COLUMNS], outlier_config)
    audit_df = _apply_cross_country_gate(audit_df, candidates_with_pc, cross_country_config)

    return audit_df.sort_values(["exp_iso3", "imp_iso3", "category", "year"]).reset_index(drop=True)


def correct_outliers_for_hs_chapter(
    input_dir, output_dir, hs_chapter, years=None, outlier_config=None, cross_country_config=None
):
    """
    Detect and correct A_3e category-level outliers for one HS chapter across all
    years using the p_ratio_t/p_ratio_c dual-confirmation screen, then write corrected
    per-year files (identical schema to A_3e) plus one audit-log parquet.

    Returns {"corrected_files": [...], "audit_log_file": Path}.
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

    print(f">>> A_3e2 cross-country correction (HS{hs_chapter})...")

    audit_df = build_audit_log(
        input_dir,
        hs_chapter,
        years=years,
        outlier_config=outlier_config,
        cross_country_config=cross_country_config,
    )

    n_corrected = int(audit_df["corrected"].sum()) if len(audit_df) else 0
    print(f"   Candidates flagged: {len(audit_df):,} | auto-corrected: {n_corrected:,}")

    corrected_files = []
    for year in years:
        filename = A3E_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
        file_path = input_dir / filename
        if not file_path.exists():
            continue
        df_year_raw = pd.read_parquet(file_path, engine="pyarrow")
        df_year_raw["year"] = year
        df_year_corrected = apply_corrections_to_year(df_year_raw, audit_df, year)
        out_file = output_dir / CORRECTED_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
        df_year_corrected.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")
        corrected_files.append(out_file)

    audit_log_file = output_dir / AUDIT_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter)
    audit_df.to_parquet(audit_log_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved {len(corrected_files)} corrected files + audit log: {audit_log_file}")

    return {"corrected_files": corrected_files, "audit_log_file": audit_log_file}
