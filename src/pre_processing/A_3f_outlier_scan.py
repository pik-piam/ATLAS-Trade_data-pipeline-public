"""
A_3f_outlier_scan: top-down first step -- scan production, region-aggregated A_3f
files for cells with an extreme price_ratio (p_ratio_t).

Uses the same two-pass leave-out rolling-median detector as A_3d2_outlier_correction's
_compute_series_candidates (duplicated here, generalized to a configurable group-key
triplet, per this repo's established per-stage-module convention -- see that module's
own docstring). Pure detection only: no auto-correction, no clean-band/history/neighbor
gates -- this stage only surfaces candidates for human review
(src/pre_processing/A_3f_drilldown.py, scripts/run_a3f_topdown_review.py).

A cell is flagged if it matches either of two patterns (mirrors the bottom-up
percentile gate's structure, but ORed together rather than ANDed, and using
price_ratio -- p_ratio_t -- for both branches rather than q_ratio/v_ratio, since it
doesn't matter which raw field nominally moved, only whether the implied unit price
looks wrong; this stage casts a wider net for human review, not a strict auto-correct
gate):

  quantity-spike: price_ratio >= P(a3f_q_ratio_percentile) AND v_raw >= P(a3f_v_raw_materiality_percentile)
  value-spike:    price_ratio >= P(a3f_v_ratio_percentile) AND q_raw >= P(a3f_q_raw_materiality_percentile)

Percentiles are computed across all Pass-1 candidates found for that region_type. The
materiality percentile (default 50th) exists specifically so a real, high-value
anomaly with a "merely" triple-digit ratio isn't buried under near-zero trade-flow
noise whose ratios reach into the millions purely because the denominator is tiny.

Flagging itself is still driven by p_ratio_t (price_ratio) alone, as above. p_ratio_c
(cross-country -- the same statistic used to gate A_3d2/A_3e2, see
cross_country_price_reference.py) is additionally computed for every candidate here
purely as an informational column for the human reviewer -- it does NOT affect which
cells get flagged. Output columns are named "p_ratio_t"/"p_ratio_c" to match the
bottom-up naming.

Read-only: never writes to data/model_inputs/.
"""

import sys
from pathlib import Path
import numpy as np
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

# --- PATH SETUP END ---

CONFIG_FILE = repo_root / "config.yaml"
with open(CONFIG_FILE) as f:
    CONFIG = yaml.safe_load(f)

DEFAULT_OUTLIER_CONFIG = CONFIG.get("outlier_correction", {})
DEFAULT_TOP_DOWN_CONFIG = CONFIG.get("top_down_review", {})

A3F_FILENAME_TEMPLATE = (
    "A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet"
)

CANDIDATE_COLUMNS = [
    "exp_region",
    "imp_region",
    "category",
    "region_type",
    "year",
    "q_raw",
    "v_raw",
    "reference_price",
    "ref_q",
    "ref_v",
    "p_ratio_t",
    "p_ratio_c",
    "reference_countries",
    "q_ratio",
    "v_ratio",
    "history_years",
    "run_length",
    "neighbors_present",
]


def _compute_series_candidates(df_hist, group_keys, config):
    """
    Detect price-anomaly candidates per `group_keys` series (e.g.
    [exp_region_col, imp_region_col, "category"]). Identical two-pass leave-out
    algorithm to A_3d2_outlier_correction._compute_series_candidates -- see that
    module's docstring for the full rationale. Output columns use the group_keys'
    own names (renamed to canonical exp_region/imp_region by the caller).
    """
    price_ratio_threshold = config["price_ratio_threshold"]
    reference_window_years = config["reference_window_years"]
    min_reference_points = config["min_reference_points"]
    half_window = (reference_window_years - 1) // 2

    df = df_hist.copy()
    df["priceable"] = (df["q"] > 0) & (df["v"] > 0) & df["q"].notna() & df["v"].notna()
    df["price"] = np.where(df["priceable"], df["v"] / df["q"], np.nan)

    priced = df.loc[df["priceable"], group_keys + ["year", "q", "v", "price"]].copy()

    out_cols = group_keys + [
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

    if priced.empty:
        return pd.DataFrame(columns=out_cols)

    priced["series_median_price"] = priced.groupby(group_keys)["price"].transform("median")
    priced["history_years"] = priced.groupby(group_keys)["price"].transform("count")
    ratio0 = np.maximum(
        priced["price"] / priced["series_median_price"],
        priced["series_median_price"] / priced["price"],
    )
    flagged = priced[ratio0 > price_ratio_threshold].copy()

    if flagged.empty:
        return pd.DataFrame(columns=out_cols)

    priced_indexed = priced.set_index(group_keys + ["year"])[["q", "v", "price"]].sort_index()

    rows = []
    for keys, grp in flagged.groupby(group_keys, sort=False):
        key_tuple = keys if isinstance(keys, tuple) else (keys,)
        flagged_years = sorted(int(y) for y in grp["year"].tolist())
        flagged_year_set = set(flagged_years)

        series_priced = priced_indexed.loc[key_tuple]
        if isinstance(series_priced, pd.Series):
            series_priced = series_priced.to_frame().T
            series_priced.index = pd.Index([flagged_years[0]], name="year")
        series_priced_years = set(int(y) for y in series_priced.index)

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

            row_dict = dict(zip(group_keys, key_tuple))
            row_dict.update(
                {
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
            rows.append(row_dict)

    return pd.DataFrame(rows, columns=out_cols)


def flag_percentile_outliers(candidates_df, top_down_config):
    """
    Flag a candidate if it matches the quantity-spike pattern (price_ratio, i.e.
    p_ratio_t, extreme AND v_raw material) OR the value-spike pattern (price_ratio
    extreme AND q_raw material). Both percentile cutoffs are computed across the
    population passed in. Pure function, no I/O. See module docstring for the
    rationale.

    Retargeted from q_ratio/v_ratio to price_ratio: price_ratio is already the single
    signal Pass 1 uses to admit a candidate in the first place (every candidate
    reaching this stage already has price_ratio > price_ratio_threshold), so it's the
    more direct "does this look like an error" measure, and it doesn't matter which
    raw field nominally moved -- only whether the implied unit price is implausible.
    """
    if candidates_df.empty:
        return candidates_df.assign(flagged=pd.Series(dtype=bool))

    p_ratio_cut_q = candidates_df["price_ratio"].quantile(
        top_down_config["a3f_q_ratio_percentile"] / 100.0
    )
    v_raw_cut = candidates_df["v_raw"].quantile(
        top_down_config["a3f_v_raw_materiality_percentile"] / 100.0
    )
    p_ratio_cut_v = candidates_df["price_ratio"].quantile(
        top_down_config["a3f_v_ratio_percentile"] / 100.0
    )
    q_raw_cut = candidates_df["q_raw"].quantile(
        top_down_config["a3f_q_raw_materiality_percentile"] / 100.0
    )

    out = candidates_df.copy()
    quantity_spike = (out["price_ratio"] >= p_ratio_cut_q) & (out["v_raw"] >= v_raw_cut)
    value_spike = (out["price_ratio"] >= p_ratio_cut_v) & (out["q_raw"] >= q_raw_cut)
    out["flagged"] = quantity_spike | value_spike
    return out


def scan_a3f_outliers(model_inputs_dir, region_type, outlier_config=None, top_down_config=None):
    """
    Read the production A_3f file for `region_type`, detect candidates, flag the
    extreme ones, and return only the flagged rows with canonical
    exp_region/imp_region column names plus a region_type tag.
    """
    if outlier_config is None:
        outlier_config = DEFAULT_OUTLIER_CONFIG
    if top_down_config is None:
        top_down_config = DEFAULT_TOP_DOWN_CONFIG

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

    min_reference_countries = top_down_config.get("p_ratio_c_min_reference_countries", 10)
    candidates = compute_p_ratio_c(
        priced[["category", "year", exp_col, imp_col, "price"]],
        candidates,
        group_col="category",
        min_reference_countries=min_reference_countries,
        exp_col=exp_col,
        imp_col=imp_col,
    )

    flagged = flag_percentile_outliers(candidates, top_down_config)
    flagged = flagged[flagged["flagged"]].drop(columns=["flagged", "price"])
    flagged = flagged.rename(
        columns={exp_col: "exp_region", imp_col: "imp_region", "price_ratio": "p_ratio_t"}
    )
    flagged["region_type"] = region_type

    return flagged[CANDIDATE_COLUMNS].reset_index(drop=True)


def scan_a3f_outliers_all_region_types(
    model_inputs_dir=None, region_types=None, outlier_config=None, top_down_config=None
):
    """Union of flagged cells across all configured region_types (default: REMIND + ATLAS)."""
    if model_inputs_dir is None:
        model_inputs_dir = defs.FINAL_OUTPUT
    if top_down_config is None:
        top_down_config = DEFAULT_TOP_DOWN_CONFIG
    if region_types is None:
        region_types = top_down_config.get("region_types", ["REMIND", "ATLAS"])

    frames = [
        scan_a3f_outliers(model_inputs_dir, region_type, outlier_config, top_down_config)
        for region_type in region_types
    ]
    return (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=CANDIDATE_COLUMNS)
    )
