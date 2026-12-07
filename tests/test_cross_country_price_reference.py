import pandas as pd
import pytest

from src.pre_processing.cross_country_price_reference import compute_p_ratio_c


def _flow(exp_iso3, imp_iso3, k, year, price):
    return {"k": k, "year": year, "exp_iso3": exp_iso3, "imp_iso3": imp_iso3, "price": price}


class TestComputePRatioC:
    def test_basic_pooled_reference_and_ratio(self):
        # exporter DEU sells to 3 other importers at price ~10; importer USA buys
        # from 3 other exporters at price ~10 too -- pooled reference ~10.
        df_hist = pd.DataFrame(
            [
                _flow("DEU", "FRA", 720711, 2020, 10.0),
                _flow("DEU", "ITA", 720711, 2020, 11.0),
                _flow("DEU", "ESP", 720711, 2020, 9.0),
                _flow("CHN", "USA", 720711, 2020, 10.5),
                _flow("JPN", "USA", 720711, 2020, 9.5),
                _flow("KOR", "USA", 720711, 2020, 10.2),
                _flow("DEU", "USA", 720711, 2020, 100.0),  # the flow under test -- 10x off
            ]
        )
        target = df_hist.iloc[[6]]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=5)

        row = out.iloc[0]
        # combined countries: 3 other importers (FRA,ITA,ESP) + 3 other exporters (CHN,JPN,KOR) = 6
        assert row["reference_countries"] == 6
        # pooled median of [10.0,11.0,9.0,10.5,9.5,10.2] = 10.1
        assert row["p_ratio_c"] == pytest.approx(100.0 / 10.1, rel=1e-6)

    def test_below_min_reference_countries_is_ineligible(self):
        df_hist = pd.DataFrame(
            [
                _flow("DEU", "FRA", 720711, 2020, 10.0),
                _flow("CHN", "USA", 720711, 2020, 10.0),
                _flow("DEU", "USA", 720711, 2020, 100.0),
            ]
        )
        target = df_hist.iloc[[2]]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=10)

        row = out.iloc[0]
        assert row["reference_countries"] == 2  # 1 other importer + 1 other exporter
        assert pd.isna(row["p_ratio_c"])

    def test_exact_boundary_at_min_reference_countries_passes(self):
        # 5 other importers (for exporter DEU) + 6 other exporters (for importer USA) = 11 >= 10
        rows = [_flow("DEU", f"IMP{i}", 720711, 2020, 10.0) for i in range(5)]
        rows += [_flow(f"EXP{i}", "USA", 720711, 2020, 10.0) for i in range(6)]
        rows.append(_flow("DEU", "USA", 720711, 2020, 50.0))
        df_hist = pd.DataFrame(rows)
        target = df_hist.iloc[[-1]]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=10)

        row = out.iloc[0]
        assert row["reference_countries"] == 11
        assert not pd.isna(row["p_ratio_c"])

    def test_one_below_boundary_fails(self):
        rows = [_flow("DEU", f"IMP{i}", 720711, 2020, 10.0) for i in range(4)]
        rows += [_flow(f"EXP{i}", "USA", 720711, 2020, 10.0) for i in range(5)]
        rows.append(_flow("DEU", "USA", 720711, 2020, 50.0))
        df_hist = pd.DataFrame(rows)
        target = df_hist.iloc[[-1]]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=10)

        row = out.iloc[0]
        assert row["reference_countries"] == 9
        assert pd.isna(row["p_ratio_c"])

    def test_only_one_group_non_empty_still_works(self):
        # zero other importers for DEU, but 10 other exporters for USA
        rows = [_flow(f"EXP{i}", "USA", 720711, 2020, 10.0) for i in range(10)]
        rows.append(_flow("DEU", "USA", 720711, 2020, 50.0))
        df_hist = pd.DataFrame(rows)
        target = df_hist.iloc[[-1]]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=10)

        row = out.iloc[0]
        assert row["reference_countries"] == 10
        assert row["p_ratio_c"] == pytest.approx(5.0)

    def test_no_other_rows_at_all_is_zero_countries(self):
        df_hist = pd.DataFrame([_flow("DEU", "USA", 720711, 2020, 50.0)])
        target = df_hist.iloc[[0]]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=1)

        row = out.iloc[0]
        assert row["reference_countries"] == 0
        assert pd.isna(row["p_ratio_c"])

    def test_reference_pool_uses_full_df_hist_not_just_target_rows(self):
        # Regression for the correctness requirement confirmed this round: df_hist
        # must be the FULL, unfiltered history -- target_rows only controls which
        # rows get a p_ratio_c computed, never which rows are eligible as reference
        # points. Here target_rows contains only the flagged row itself; the
        # reference countries must still be found in the wider df_hist.
        df_hist = pd.DataFrame(
            [_flow("DEU", f"IMP{i}", 720711, 2020, 10.0) for i in range(5)]
            + [_flow(f"EXP{i}", "USA", 720711, 2020, 10.0) for i in range(6)]
            + [_flow("DEU", "USA", 720711, 2020, 50.0)]
        )
        target = df_hist.iloc[[-1]]  # only the flow under test, none of the reference rows

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=10)

        assert out.iloc[0]["reference_countries"] == 11

    def test_empty_target_rows_returns_empty_typed_frame(self):
        df_hist = pd.DataFrame([_flow("DEU", "USA", 720711, 2020, 50.0)])
        target = df_hist.iloc[0:0]

        out = compute_p_ratio_c(df_hist, target, group_col="k", min_reference_countries=10)

        assert out.empty
        assert "p_ratio_c" in out.columns
        assert "reference_countries" in out.columns

    def test_category_group_col_works_the_same_way(self):
        df_hist = pd.DataFrame(
            [
                {
                    "category": "rebar",
                    "year": 2020,
                    "exp_iso3": "DEU",
                    "imp_iso3": "FRA",
                    "price": 10.0,
                },
                {
                    "category": "rebar",
                    "year": 2020,
                    "exp_iso3": "CHN",
                    "imp_iso3": "USA",
                    "price": 10.0,
                },
                {
                    "category": "rebar",
                    "year": 2020,
                    "exp_iso3": "DEU",
                    "imp_iso3": "USA",
                    "price": 100.0,
                },
            ]
        )
        target = df_hist.iloc[[2]]

        out = compute_p_ratio_c(df_hist, target, group_col="category", min_reference_countries=2)

        row = out.iloc[0]
        assert row["reference_countries"] == 2
        assert row["p_ratio_c"] == pytest.approx(10.0)
