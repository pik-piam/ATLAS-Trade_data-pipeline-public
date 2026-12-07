"""
A_3d2: Outlier detection & correction for BACI bilateral HS6 trade series.

Detects isolated single-year quantity/value reporting errors in a bilateral
(exp_iso3, imp_iso3, k) trade series using a two-pass, leave-out rolling-median
test on the implied unit price (v/q), and auto-corrects only the two "obvious"
cases where one field stays on-trend while the other is the sole outlier
("quantity_culprit" / "value_culprit"). Ambiguous cases ("both_move" / "other")
are logged but never modified. See config.yaml's `outlier_correction` section
for the thresholds used below.
"""

import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np
import yaml

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import config.definitions as defs

# --- PATH SETUP END ---

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)

DEFAULT_OUTLIER_CONFIG = CONFIG.get("outlier_correction", {})

A3D_FILENAME_TEMPLATE = (
    "A_3d_merged_bilateral_trade_with_transport_costs_iso3_HS{hs_chapter}_Y{year}.parquet"
)
A3D2_FILENAME_TEMPLATE = (
    "A_3d2_outlier_corrected_bilateral_trade_iso3_HS{hs_chapter}_Y{year}.parquet"
)
AUDIT_FILENAME_TEMPLATE = "A_3d2_outlier_audit_log_HS{hs_chapter}.parquet"

GROUP_KEYS = ["exp_iso3", "imp_iso3", "k"]

CANDIDATE_COLUMNS = [
    "exp_iso3",
    "imp_iso3",
    "k",
    "hs_chapter",
    "year",
    "q_raw",
    "v_raw",
    "reference_price",
    "ref_q",
    "ref_v",
    "price_ratio",
    "q_ratio",
    "v_ratio",
    "history_years",
    "run_length",
    "neighbors_present",
]

AUDIT_COLUMNS = CANDIDATE_COLUMNS + [
    "bucket",
    "corrected",
    "q_corrected",
    "v_corrected",
    "reason_not_corrected",
]


def _load_hs_chapter_history(input_dir, hs_chapter, years=None):
    """
    Load and concatenate all available per-year A_3d files for one HS chapter.

    Mirrors the file-discovery pattern already used in
    A_3f_regional_aggregation.py's aggregate_all_years_hs_to_regional().
    """
    input_dir = Path(input_dir)
    if years is None:
        years = range(defs.START_YEAR, defs.END_YEAR + 1)

    all_dfs = []
    for year in years:
        filename = A3D_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
        file_path = input_dir / filename
        if file_path.exists():
            df = pd.read_parquet(file_path, engine="pyarrow")
            df["year"] = year
            all_dfs.append(df)
        else:
            print(f"   Missing: HS{hs_chapter} Y{year}")

    if not all_dfs:
        print(f"Error: No A_3d files found for HS{hs_chapter} in {input_dir}")
        return None

    df_hist = pd.concat(all_dfs, ignore_index=True)
    print(f"   Loaded HS{hs_chapter}: {len(df_hist):,} rows across {len(all_dfs)} years")
    return df_hist


def _compute_series_candidates(df_hist, hs_chapter, config):
    """
    Detect price-anomaly candidates per (exp_iso3, imp_iso3, k) series.

    Pass 1 (vectorized, cheap): flag years where price deviates by more than
    `price_ratio_threshold` from the whole-series median price. A genuine strong
    outlier sits at an extreme sorted rank, so including it in "its own" median
    barely perturbs the result -- this whole-series median is a safe, cheap
    stand-in for a true leave-one-out median at this screening stage.

    Pass 2 (per-candidate, refined): for each Pass-1 candidate, recompute the
    reference as the median of q/v/price over the calendar years actually
    present (as real, priceable rows) within a centered window, excluding
    EVERY year flagged for that series in Pass 1 -- not just the candidate year
    itself. This is what correctly handles back-to-back multi-year runs (e.g.
    two consecutive corrupted years): a single-exclusion window would still be
    contaminated by the other bad year.

    A row is "priceable" iff q>0, v>0, and neither is null -- q=0-with-value is
    a legitimate BACI "quantity not reported" convention, not the unit-error
    pattern this module targets, so such rows never become candidates.

    Returns one row per (exp_iso3, imp_iso3, k, year) Pass-1 candidate, columns
    per CANDIDATE_COLUMNS. Empty (zero-row, correctly-typed) frame if none found.
    """
    price_ratio_threshold = config["price_ratio_threshold"]
    reference_window_years = config["reference_window_years"]
    min_reference_points = config["min_reference_points"]
    half_window = (reference_window_years - 1) // 2

    df = df_hist.copy()
    df["priceable"] = (df["q"] > 0) & (df["v"] > 0) & df["q"].notna() & df["v"].notna()
    df["price"] = np.where(df["priceable"], df["v"] / df["q"], np.nan)

    priced = df.loc[df["priceable"], GROUP_KEYS + ["year", "q", "v", "price"]].copy()

    if priced.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    # --- Pass 1: vectorized whole-series median screen ---
    priced["series_median_price"] = priced.groupby(GROUP_KEYS)["price"].transform("median")
    priced["history_years"] = priced.groupby(GROUP_KEYS)["price"].transform("count")
    ratio0 = np.maximum(
        priced["price"] / priced["series_median_price"],
        priced["series_median_price"] / priced["price"],
    )
    flagged = priced[ratio0 > price_ratio_threshold].copy()

    if flagged.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    # --- Pass 2: per-candidate refined reference (only over the small flagged set) ---
    priced_indexed = priced.set_index(GROUP_KEYS + ["year"])[["q", "v", "price"]].sort_index()

    rows = []
    for keys, grp in flagged.groupby(GROUP_KEYS, sort=False):
        exp_iso3, imp_iso3, k = keys
        flagged_years = sorted(int(y) for y in grp["year"].tolist())
        flagged_year_set = set(flagged_years)

        series_priced = priced_indexed.loc[(exp_iso3, imp_iso3, k)]
        if isinstance(series_priced, pd.Series):
            series_priced = series_priced.to_frame().T
            series_priced.index = pd.Index([flagged_years[0]], name="year")
        series_priced_years = set(int(y) for y in series_priced.index)

        # Consecutive-calendar-year run length among this series' flagged years.
        run_length_by_year = {}
        run = []
        for y in flagged_years:
            if run and y == run[-1] + 1:
                run.append(y)
            else:
                for ry in run:
                    run_length_by_year[ry] = len(run)
                run = [y]
        for ry in run:
            run_length_by_year[ry] = len(run)

        history_years = int(grp["history_years"].iloc[0])

        for _, row in grp.iterrows():
            t = int(row["year"])
            window_years = [
                y
                for y in range(t - half_window, t + half_window + 1)
                if y != t and y not in flagged_year_set and y in series_priced_years
            ]

            if len(window_years) < min_reference_points:
                reference_price = np.nan
                ref_q = np.nan
                ref_v = np.nan
            else:
                window_data = series_priced.loc[window_years]
                reference_price = float(window_data["price"].median())
                ref_q = float(window_data["q"].median())
                ref_v = float(window_data["v"].median())

            def _sym_ratio(x, ref):
                if ref is None or np.isnan(ref) or ref == 0:
                    return np.nan
                return max(x / ref, ref / x)

            price_ratio = _sym_ratio(float(row["price"]), reference_price)
            q_ratio = _sym_ratio(float(row["q"]), ref_q)
            v_ratio = _sym_ratio(float(row["v"]), ref_v)

            neighbors_present = (t - 1) in series_priced_years and (t + 1) in series_priced_years

            rows.append(
                {
                    "exp_iso3": exp_iso3,
                    "imp_iso3": imp_iso3,
                    "k": int(k),
                    "hs_chapter": hs_chapter,
                    "year": t,
                    "q_raw": float(row["q"]),
                    "v_raw": float(row["v"]),
                    "reference_price": reference_price,
                    "ref_q": ref_q,
                    "ref_v": ref_v,
                    "price_ratio": price_ratio,
                    "q_ratio": q_ratio,
                    "v_ratio": v_ratio,
                    "history_years": history_years,
                    "run_length": run_length_by_year[t],
                    "neighbors_present": neighbors_present,
                }
            )

    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)


def _classify_candidates(df_candidates, config):
    """
    Apply strict eligibility gates and assign bucket / correction outcome.

    Gates are evaluated in priority order (first failing gate wins):
    insufficient_history -> missing_calendar_neighbor -> below_materiality_floor
    -> insufficient_reference_points -> [bucket classification] ->
    multi_year_run_excluded (culprit buckets only) -> both_move -> other -> corrected.

    Pure function, no I/O -- fully unit-testable on small synthetic frames.
    """
    df = df_candidates.copy()
    if df.empty:
        for col in ["bucket", "corrected", "q_corrected", "v_corrected", "reason_not_corrected"]:
            df[col] = pd.Series(dtype=object)
        return df[AUDIT_COLUMNS]

    threshold = config["price_ratio_threshold"]
    clean_max_dev = config["clean_variable_max_deviation"]

    reason = pd.Series(pd.NA, index=df.index, dtype=object)
    resolved = pd.Series(False, index=df.index)

    def apply_gate(fail_mask, reason_code):
        newly = (~resolved) & fail_mask.fillna(False)
        reason.loc[newly] = reason_code
        resolved.loc[newly] = True

    apply_gate(df["history_years"] < config["min_history_years"], "insufficient_history")
    if config["require_both_calendar_neighbors_A3d"]:
        apply_gate(~df["neighbors_present"], "missing_calendar_neighbor")
    apply_gate(df["v_raw"] < config["materiality_floor_usd_thousand"], "below_materiality_floor")
    apply_gate(df["reference_price"].isna(), "insufficient_reference_points")

    # Bucket classification (only meaningful where a reference could be computed).
    has_ref = df["reference_price"].notna()
    q_off = has_ref & (df["q_ratio"] > threshold)
    v_off = has_ref & (df["v_ratio"] > threshold)
    q_clean = has_ref & (df["q_ratio"] <= clean_max_dev)
    v_clean = has_ref & (df["v_ratio"] <= clean_max_dev)

    bucket = pd.Series(pd.NA, index=df.index, dtype=object)
    bucket.loc[has_ref & q_off & v_clean] = "quantity_culprit"
    bucket.loc[has_ref & v_off & q_clean & bucket.isna()] = "value_culprit"
    bucket.loc[has_ref & q_off & v_off & bucket.isna()] = "both_move"
    bucket.loc[has_ref & bucket.isna()] = "other"
    df["bucket"] = bucket

    is_culprit = bucket.isin(["quantity_culprit", "value_culprit"])
    apply_gate(
        (~resolved)
        & is_culprit
        & (df["run_length"] > config["max_consecutive_run_length_correctable"]),
        "multi_year_run_excluded",
    )
    apply_gate((~resolved) & (bucket == "both_move"), "both_move")
    apply_gate((~resolved) & (bucket == "other"), "other")

    corrected = (~resolved) & is_culprit
    q_corrected = df["q_raw"].copy()
    v_corrected = df["v_raw"].copy()
    is_qty = corrected & (bucket == "quantity_culprit")
    is_val = corrected & (bucket == "value_culprit")
    q_corrected.loc[is_qty] = df.loc[is_qty, "v_raw"] / df.loc[is_qty, "reference_price"]
    v_corrected.loc[is_val] = df.loc[is_val, "q_raw"] * df.loc[is_val, "reference_price"]

    df["corrected"] = corrected
    df["q_corrected"] = q_corrected
    df["v_corrected"] = v_corrected
    df["reason_not_corrected"] = reason.where(~corrected, None)

    return df[AUDIT_COLUMNS]


def build_audit_log(input_dir, hs_chapter, years=None, config=None):
    """
    Detect and classify quantity/value outliers for one HS chapter, without
    writing any corrected trade file -- just the audit log. Useful standalone
    for inspection/tuning and as the basis for tests.
    """
    if config is None:
        config = DEFAULT_OUTLIER_CONFIG
    if years is None:
        years = list(range(defs.START_YEAR, defs.END_YEAR + 1))

    df_hist = _load_hs_chapter_history(input_dir, hs_chapter, years=years)
    if df_hist is None:
        return pd.DataFrame(columns=AUDIT_COLUMNS)

    candidates = _compute_series_candidates(df_hist, hs_chapter, config)
    audit_df = _classify_candidates(candidates, config)
    return audit_df.sort_values(["exp_iso3", "imp_iso3", "k", "year"]).reset_index(drop=True)


def apply_corrections_to_year(df_year_raw, audit_df, year):
    """
    Overwrite q/v for rows in df_year_raw that match a candidate in audit_df
    for this year. Every candidate row (corrected or not) carries
    q_corrected==q_raw / v_corrected==v_raw when uncorrected, so this
    merge-and-overwrite is safe and unconditional -- no branching on the
    `corrected` flag is needed. Column set/order of df_year_raw is preserved.
    """
    year_audit = audit_df[audit_df["year"] == year]
    if year_audit.empty:
        return df_year_raw.copy()

    merge_cols = year_audit[["exp_iso3", "imp_iso3", "k", "q_corrected", "v_corrected"]]
    merged = df_year_raw.merge(merge_cols, on=["exp_iso3", "imp_iso3", "k"], how="left")

    has_correction = merged["q_corrected"].notna()
    merged["q"] = np.where(has_correction, merged["q_corrected"], merged["q"])
    merged["v"] = np.where(has_correction, merged["v_corrected"], merged["v"])

    return merged[df_year_raw.columns]


def correct_outliers_for_hs_chapter(input_dir, output_dir, hs_chapter, years=None, config=None):
    """
    Detect and correct BACI quantity/value outliers for one HS chapter across
    all years, then write corrected per-year trade files (identical schema to
    A_3d) plus one audit-log parquet.

    Returns {"corrected_files": [...], "audit_log_file": Path}.
    """
    if config is None:
        config = DEFAULT_OUTLIER_CONFIG
    if years is None:
        years = list(range(defs.START_YEAR, defs.END_YEAR + 1))

    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    print(f">>> A_3d2: Outlier Detection & Correction (HS{hs_chapter})...")

    df_hist = _load_hs_chapter_history(input_dir, hs_chapter, years=years)
    if df_hist is None:
        return {"corrected_files": [], "audit_log_file": None}

    candidates = _compute_series_candidates(df_hist, hs_chapter, config)
    audit_df = _classify_candidates(candidates, config)
    audit_df = audit_df.sort_values(["exp_iso3", "imp_iso3", "k", "year"]).reset_index(drop=True)

    n_corrected = int(audit_df["corrected"].sum()) if len(audit_df) else 0
    print(f"   Candidates flagged: {len(audit_df):,} | auto-corrected: {n_corrected:,}")

    corrected_files = []
    for year in years:
        df_year_raw = df_hist[df_hist["year"] == year].reset_index(drop=True)
        if df_year_raw.empty:
            continue
        df_year_corrected = apply_corrections_to_year(df_year_raw, audit_df, year)
        out_file = output_dir / A3D2_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
        df_year_corrected.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")
        corrected_files.append(out_file)

    audit_log_file = output_dir / AUDIT_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter)
    audit_df.to_parquet(audit_log_file, index=False, compression="snappy", engine="pyarrow")
    print(f"   Saved {len(corrected_files)} corrected files + audit log: {audit_log_file}")

    return {"corrected_files": corrected_files, "audit_log_file": audit_log_file}
