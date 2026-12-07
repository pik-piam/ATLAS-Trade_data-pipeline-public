"""
A_3d1_manual_review_correction: applies a small, hand-curated set of confirmed BACI
data-entry fixes (data/processed_data/A_3d1_manually_reviewed/A_3d1_manual_reviewed_outliers.csv
-- one row per (exp_iso3, imp_iso3, k, year), sourced by hand from WITS/Comtrade) onto raw A_3d,
producing a same-schema, same-filename-template A_3d substitute directory.

Test-pipeline building block: read-only against production A_3d_merged_trade/, writes only to a
new A_3d1_manually_corrected_trade/ directory (see scripts/run_a3d1_manual_review_test_pipeline.py
for the full chain -- A_3d1 correction -> A_3e categorisation -> A_3e2 cross-country correction ->
top-down drilldown -- all pointed at this new directory instead of production A_3d).
"""

import sys
import os
import csv
from pathlib import Path
import numpy as np
import pandas as pd

# --- PATH SETUP START ---
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import config.definitions as defs
from src.pre_processing.A_3d2_outlier_correction import A3D_FILENAME_TEMPLATE

# --- PATH SETUP END ---

DEFAULT_REVIEW_CSV = (
    repo_root
    / "data"
    / "processed_data"
    / "A_3d1_manually_reviewed"
    / "A_3d1_manual_reviewed_outliers.csv"
)

REVIEW_CSV_DIR = repo_root / "data" / "processed_data" / "A_3d1_manually_reviewed"
REVIEW_CSV_FILENAME_TEMPLATE = "A_3d1_manual_reviewed_outliers_HS{hs_chapter}.csv"

REVIEW_KEY = ["exp_iso3", "imp_iso3", "k", "year"]

REVIEW_CSV_HEADER = [
    "exp_iso3",
    "imp_iso3",
    "k",
    "year",
    "hs_chapter",
    "category",
    "q",
    "v",
    "source_exp_region",
    "source_imp_region",
    "source_region_type",
    "q_manual",
    "v_manual",
    "reviewer",
    "review_date",
    "review_notes",
]


def default_review_csv_for_chapter(hs_chapter):
    """Path to the per-HS2-chapter manual-review CSV, e.g.
    A_3d1_manually_reviewed/A_3d1_manual_reviewed_outliers_HS72.csv."""
    return REVIEW_CSV_DIR / REVIEW_CSV_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter)


def ensure_review_csv_exists(hs_chapter):
    """
    Scaffold an empty, header-only per-chapter manual-review CSV the first time A_3d
    processes a new HS chapter, so rule a_3d2_cross_country_correction's review_csv
    input (a plain, non-generated Snakemake rule input) is satisfied without a human
    having to hand-create the file before the first run.

    Deliberately called as a plain filesystem side effect from the A_3d merge script,
    NOT wired up as a Snakemake rule output: Snakemake deletes a rule's declared
    outputs before re-running it (e.g. on --rerun-triggers code/params firing from an
    unrelated Snakefile edit, or --forceall), which would silently wipe out real
    hand-curated review rows the moment the file were ever treated as regenerable.
    A side effect that only ever creates the file when it's absent, and is otherwise a
    no-op, is safe to call on every A_3d run without risking the file's contents.

    Uses exclusive ("x" mode) file creation so concurrent per-year A_3d jobs for the
    same HS chapter (Snakemake commonly runs many years of one chapter in parallel)
    can't race to create the file -- the loser of the race just hits FileExistsError
    and does nothing, matching the case where the file already existed.

    Returns True if the file was created here, False if it already existed.
    """
    path = default_review_csv_for_chapter(hs_chapter)
    if path.exists():
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", newline="") as f:
            csv.writer(f).writerow(REVIEW_CSV_HEADER)
    except FileExistsError:
        return False
    return True


def _load_manual_reviews(review_csv_path):
    """
    Read the hand-curated review CSV and return only genuine, actionable rows: has a
    complete lookup key (exp_iso3, imp_iso3, k, year, hs_chapter) AND at least one of
    q_manual/v_manual filled in. The source CSV carries many fully-blank trailing rows
    (spreadsheet artifacts) -- those are dropped here, not treated as corrections.
    """
    review_csv_path = Path(review_csv_path)
    if not review_csv_path.exists():
        return pd.DataFrame(columns=REVIEW_KEY + ["hs_chapter", "q_manual", "v_manual"])

    df = pd.read_csv(review_csv_path)
    key_cols = REVIEW_KEY + ["hs_chapter"]
    df = df.dropna(subset=key_cols)
    df = df[df["q_manual"].notna() | df["v_manual"].notna()]
    if df.empty:
        return df

    df["exp_iso3"] = df["exp_iso3"].astype(str)
    df["imp_iso3"] = df["imp_iso3"].astype(str)
    df["k"] = df["k"].astype(int)
    df["year"] = df["year"].astype(int)
    df["hs_chapter"] = df["hs_chapter"].astype(int)
    return df


def apply_manual_reviews_to_a3d(
    input_dir, output_dir, review_csv_path=None, hs_chapters=None, years=None
):
    """
    For every (hs_chapter, year) A_3d file in input_dir, overwrite q/v for rows whose
    (exp_iso3, imp_iso3, k, year) key matches a manual-review row, using that row's
    q_manual/v_manual. Every other row (including any manual-review row that matches
    nothing) is left exactly as in the source file. Writes one file per (hs_chapter,
    year) to output_dir using the same A3D_FILENAME_TEMPLATE naming as production A_3d,
    so output_dir is a drop-in substitute anywhere downstream reads that schema/naming.

    Returns {"corrected_files": [...], "n_manual_corrections_applied": int}.
    """
    if review_csv_path is None:
        review_csv_path = DEFAULT_REVIEW_CSV
    if hs_chapters is None:
        hs_chapters = defs.HS_CHAPTERS
    if years is None:
        years = list(range(defs.START_YEAR, defs.END_YEAR + 1))

    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    reviews = _load_manual_reviews(review_csv_path)
    print(f"   {len(reviews)} usable manual-review row(s) loaded from {review_csv_path}")

    corrected_files = []
    n_applied = 0
    matched_keys = set()

    for hs_chapter in hs_chapters:
        chapter_reviews = (
            reviews[reviews["hs_chapter"] == hs_chapter] if not reviews.empty else reviews
        )

        for year in years:
            file_path = input_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
            if not file_path.exists():
                continue

            df = pd.read_parquet(file_path, engine="pyarrow")

            year_reviews = (
                chapter_reviews[chapter_reviews["year"] == year]
                if not chapter_reviews.empty
                else chapter_reviews
            )
            if not year_reviews.empty:
                merge_cols = year_reviews[REVIEW_KEY + ["q_manual", "v_manual"]]
                df = df.merge(merge_cols, on=REVIEW_KEY, how="left")
                has_q = df["q_manual"].notna()
                has_v = df["v_manual"].notna()
                applied_mask = has_q | has_v
                n_applied += int(applied_mask.sum())
                for _, row in df.loc[applied_mask, REVIEW_KEY].iterrows():
                    matched_keys.add(tuple(row))
                df["q"] = np.where(has_q, df["q_manual"], df["q"])
                df["v"] = np.where(has_v, df["v_manual"], df["v"])
                df = df.drop(columns=["q_manual", "v_manual"])

            out_file = output_dir / A3D_FILENAME_TEMPLATE.format(hs_chapter=hs_chapter, year=year)
            df.to_parquet(out_file, index=False, compression="snappy", engine="pyarrow")
            corrected_files.append(out_file)

    if not reviews.empty:
        review_keys = set(map(tuple, reviews[REVIEW_KEY].values.tolist()))
        unmatched = review_keys - matched_keys
        if unmatched:
            print(
                f"   WARNING: {len(unmatched)} manual-review row(s) matched no A_3d row: {sorted(unmatched)}"
            )

    print(
        f"   Applied {n_applied} manual correction(s) across {len(corrected_files)} file(s) -> {output_dir}"
    )
    return {"corrected_files": corrected_files, "n_manual_corrections_applied": n_applied}


def apply_manual_reviews_to_df(df_hist, review_csv_path=None, hs_chapter=None):
    """
    In-memory counterpart to apply_manual_reviews_to_a3d: overwrite q/v in an
    already-loaded, multi-year DataFrame (as produced by
    A_3d2_outlier_correction._load_hs_chapter_history) wherever a manual-review row
    matches on REVIEW_KEY, using q_manual/v_manual. No file is written here -- this
    exists so a caller (A_3d2_cross_country_correction.correct_outliers_for_hs_chapter)
    can fold manual overrides into the same in-memory pass as automated correction,
    instead of materializing a full drop-in-replacement copy of A_3d for a handful of
    changed rows.

    review_csv_path defaults to the per-chapter file (default_review_csv_for_chapter)
    when hs_chapter is given, else DEFAULT_REVIEW_CSV.

    Deliberately NOT a merge: reviews.shape[0] is always tiny (a handful of hand-curated
    rows) while df_hist can be millions of rows, and a merge/join allocates an entire
    second copy of df_hist just to apply a few overrides -- expensive enough to be the
    actual memory bottleneck on large chapters. Instead, mutates df_hist in place: for
    each (small) review row, builds a boolean mask over the (large) df_hist and assigns
    q/v only for matching rows -- no full-table copy.

    Returns (df_hist, n_applied) -- df_hist is the same object, mutated in place (safe
    here since the only caller passes a freshly-loaded df_hist it doesn't reuse
    elsewhere).
    """
    if review_csv_path is None:
        review_csv_path = (
            default_review_csv_for_chapter(hs_chapter)
            if hs_chapter is not None
            else DEFAULT_REVIEW_CSV
        )

    reviews = _load_manual_reviews(review_csv_path)
    if hs_chapter is not None and not reviews.empty:
        reviews = reviews[reviews["hs_chapter"] == hs_chapter]
    if reviews.empty:
        return df_hist, 0

    n_applied = 0
    for _, row in reviews.iterrows():
        mask = (
            (df_hist["exp_iso3"] == row["exp_iso3"])
            & (df_hist["imp_iso3"] == row["imp_iso3"])
            & (df_hist["k"] == row["k"])
            & (df_hist["year"] == row["year"])
        )
        if not mask.any():
            continue
        n_applied += int(mask.sum())
        if pd.notna(row["q_manual"]):
            df_hist.loc[mask, "q"] = row["q_manual"]
        if pd.notna(row["v_manual"]):
            df_hist.loc[mask, "v"] = row["v_manual"]

    return df_hist, n_applied
