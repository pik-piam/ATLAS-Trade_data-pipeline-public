"""
cross_country_price_reference: shared helper computing p_ratio_c ("cross-country"
price ratio) -- for a bilateral trade flow (exp_iso3, imp_iso3, group_col, year,
price), compares its price against what OTHER countries paid/charged for the same
product/category in the same year, rather than against its own history across years
(that's p_ratio_t, i.e. today's existing price_ratio, computed elsewhere unchanged).

For a flow (exp_iso3=E, imp_iso3=M, group_col=X, year=Y, price=p):
  - Group A: other rows with (X, Y, exp_iso3=E) -- what E charged other importers for
    X in Y.
  - Group B: other rows with (X, Y, imp_iso3=M) -- what M paid other exporters for X
    in Y.
  - Reference price = median of the pooled prices from Group A union Group B.
  - Eligibility: count(distinct imp_iso3 in A) + count(distinct exp_iso3 in B) must be
    >= min_reference_countries, else p_ratio_c is undefined (NaN).
  - p_ratio_c = max(p / ref, ref / p).

Deliberate exception to this repo's per-stage-module duplication convention: every
consumer of this function (A_3d2_cross_country_correction.py,
A_3e2_cross_country_correction.py) is new code from this session, so sharing carries
no risk to previously-tested logic, and this pooled-group-median cross-sectional
statistic is easy to get subtly wrong if duplicated multiple times.
"""

import numpy as np
import pandas as pd


def compute_p_ratio_c(
    df_hist, target_rows, group_col, min_reference_countries, exp_col="exp_iso3", imp_col="imp_iso3"
):
    """
    df_hist: the COMPLETE, unfiltered priced history (columns: group_col, "year",
        exp_col, imp_col, "price") -- must include every country's/region's normal
        trade flows, not just already-flagged candidates, or the reference pool
        becomes self-defeating (see this module's docstring / the plan this was built
        from).
    target_rows: rows needing p_ratio_c computed (same columns as df_hist) --
        typically a much smaller subset (e.g. only rows that already cleared a cheap
        p_ratio_t pre-screen), passed in purely for efficiency; df_hist itself is
        never filtered down.
    group_col: "k" (A_3d level) or "category" (A_3e/A_3f level).
    min_reference_countries: minimum combined distinct-entity count (distinct other
        importers for the same exporter + distinct other exporters for the same
        importer) required for p_ratio_c to be defined.
    exp_col / imp_col: column names identifying the two sides of the bilateral flow --
        default "exp_iso3"/"imp_iso3" (country level, A_3d/A_3e). Pass "exp_region"/
        "imp_region" (or the ATLAS equivalents) to compute the same statistic at
        region level (A_3f top-down).

    Returns target_rows with two new columns: "p_ratio_c" (float, NaN if ineligible)
    and "reference_countries" (int, the combined distinct-entity count).
    """
    out = target_rows.copy()
    if out.empty:
        out["p_ratio_c"] = pd.Series(dtype=float)
        out["reference_countries"] = pd.Series(dtype=int)
        return out

    grouped = df_hist.set_index([group_col, "year"]).sort_index()

    p_ratio_c_values = []
    ref_country_counts = []

    for _, row in out.iterrows():
        key = (row[group_col], row["year"])
        exp_entity = row[exp_col]
        imp_entity = row[imp_col]
        price = row["price"]

        try:
            pool = grouped.loc[key]
        except KeyError:
            pool = None

        if pool is None:
            group_a = group_b = None
        elif isinstance(pool, pd.Series):
            # Exact single-row match on the (group_col, year) key -- that one row is
            # this flow itself, so there are no other rows to compare against.
            group_a = group_b = None
        else:
            group_a = pool[(pool[exp_col] == exp_entity) & (pool[imp_col] != imp_entity)]
            group_b = pool[(pool[imp_col] == imp_entity) & (pool[exp_col] != exp_entity)]

        if group_a is None:
            n_countries = 0
            ref_price = np.nan
        else:
            n_countries = group_a[imp_col].nunique() + group_b[exp_col].nunique()
            if n_countries < min_reference_countries:
                ref_price = np.nan
            else:
                ref_price = pd.concat([group_a["price"], group_b["price"]]).median()

        if pd.isna(ref_price) or ref_price == 0:
            p_ratio_c_values.append(np.nan)
        else:
            p_ratio_c_values.append(max(price / ref_price, ref_price / price))
        ref_country_counts.append(n_countries)

    out["p_ratio_c"] = p_ratio_c_values
    out["reference_countries"] = ref_country_counts
    return out
