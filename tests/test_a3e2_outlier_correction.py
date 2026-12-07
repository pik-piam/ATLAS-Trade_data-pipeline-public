import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_3e2_outlier_correction import (
    _classify_candidates,
    _compute_series_candidates,
    apply_corrections_to_year,
    build_audit_log,
    correct_outliers_for_hs_chapter,
)

# Mirrors tests/test_a3d2_outlier_correction.py's BASE_CONFIG exactly (same statistical
# logic, only the group key differs: category instead of k).
BASE_CONFIG = {
    "price_ratio_threshold": 8.0,
    "clean_variable_max_deviation": 1.5,
    "min_history_years": 5,
    "min_reference_points": 3,
    "reference_window_years": 5,
    "require_both_calendar_neighbors_A3e": True,
    "max_consecutive_run_length_correctable": 1,
    "materiality_floor_usd_thousand": 50,
}


def _series_df(exp_iso3, imp_iso3, category, records):
    """records: list of (year, q, v) tuples for one (exp_iso3, imp_iso3, category) series."""
    return pd.DataFrame(
        [
            {
                "exp_iso3": exp_iso3,
                "imp_iso3": imp_iso3,
                "category": category,
                "exp_region": "EUR",
                "imp_region": "USA",
                "q": q,
                "v": v,
                "year": year,
            }
            for year, q, v in records
        ]
    )


def _candidate_row(**overrides):
    row = {
        "exp_iso3": "DEU",
        "imp_iso3": "USA",
        "category": "HS72_core",
        "hs_chapter": 72,
        "year": 2019,
        "q_raw": 1000.0,
        "v_raw": 1000.0,
        "reference_price": 10.0,
        "ref_q": 100.0,
        "ref_v": 1000.0,
        "price_ratio": 10.0,
        "q_ratio": 10.0,
        "v_ratio": 1.0,
        "history_years": 10,
        "run_length": 1,
        "neighbors_present": True,
    }
    row.update(overrides)
    return row


class TestComputeSeriesCandidates:
    def test_isolated_spike_flagged_with_clean_reference(self):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))
        df = _series_df("DEU", "USA", "HS72_core", records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert len(out) == 1
        row = out.iloc[0]
        assert row["year"] == 2019
        assert row["category"] == "HS72_core"
        assert row["reference_price"] == pytest.approx(1.0)
        assert row["q_ratio"] == pytest.approx(10.0)
        assert row["v_ratio"] == pytest.approx(1.0)
        assert row["history_years"] == 9
        assert row["run_length"] == 1

    def test_two_year_run_reference_excludes_both_years(self):
        records = [(y, 100.0, 100.0) for y in range(2010, 2017) if y not in (2013, 2014)]
        records += [(2013, 1000.0, 100.0), (2014, 1000.0, 100.0)]
        df = _series_df("CAN", "EGY", "rebar", records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert set(out["year"]) == {2013, 2014}
        for _, row in out.iterrows():
            assert row["reference_price"] == pytest.approx(1.0)
            assert row["run_length"] == 2

    def test_different_categories_are_independent_series(self):
        # Same country pair, two different categories in the same year -- a spike in one
        # category must not contaminate the other's reference or get merged into one series.
        records_core = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records_core.append((2019, 1000.0, 100.0))
        records_rebar = [(y, 50.0, 50.0) for y in range(2015, 2024)]  # no spike at all

        df = pd.concat(
            [
                _series_df("DEU", "USA", "HS72_core", records_core),
                _series_df("DEU", "USA", "rebar", records_rebar),
            ],
            ignore_index=True,
        )

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert len(out) == 1
        assert out.iloc[0]["category"] == "HS72_core"

    def test_genuine_volume_growth_with_stable_price_never_flagged(self):
        records = [(y, 1.0, 1.0) for y in range(2015, 2020)] + [
            (y, 1000.0, 1000.0) for y in range(2020, 2025)
        ]
        df = _series_df("CHN", "IND", "HS72_core", records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert out.empty

    def test_nan_and_zero_quantity_rows_excluded_from_candidacy_and_reference(self):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y not in (2019, 2020)]
        records.append((2019, 0.0, 100.0))
        records.append((2020, 1000.0, 100.0))
        df = _series_df("DEU", "USA", "HS72_core", records)
        df.loc[df["year"] == 2019, "q"] = np.nan

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert set(out["year"]) == {2020}
        assert out.iloc[0]["reference_price"] == pytest.approx(1.0)
        assert out.iloc[0]["history_years"] == 8


class TestClassifyCandidates:
    def test_quantity_culprit_is_corrected(self):
        df = pd.DataFrame([_candidate_row(q_ratio=10.0, v_ratio=1.1)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "quantity_culprit"
        assert bool(row["corrected"]) is True
        assert row["q_corrected"] == pytest.approx(row["v_raw"] / row["reference_price"])
        assert row["v_corrected"] == pytest.approx(row["v_raw"])

    def test_value_culprit_is_corrected(self):
        df = pd.DataFrame([_candidate_row(q_ratio=1.1, v_ratio=10.0)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "value_culprit"
        assert bool(row["corrected"]) is True
        assert row["v_corrected"] == pytest.approx(row["q_raw"] * row["reference_price"])

    def test_both_move_is_not_corrected(self):
        df = pd.DataFrame([_candidate_row(q_ratio=10.0, v_ratio=10.0)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "both_move"
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "both_move"

    def test_insufficient_history_blocks_correction(self):
        df = pd.DataFrame([_candidate_row(history_years=3)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "insufficient_history"

    def test_missing_calendar_neighbor_blocks_correction(self):
        df = pd.DataFrame([_candidate_row(neighbors_present=False)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "missing_calendar_neighbor"

    def test_below_materiality_floor_blocks_correction(self):
        df = pd.DataFrame([_candidate_row(v_raw=10.0)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "below_materiality_floor"

    def test_multi_year_run_excluded_by_default_but_correctable_via_config(self):
        df = pd.DataFrame([_candidate_row(run_length=2)])

        out_default = _classify_candidates(df, BASE_CONFIG)
        assert bool(out_default.iloc[0]["corrected"]) is False
        assert out_default.iloc[0]["reason_not_corrected"] == "multi_year_run_excluded"

        looser_config = {**BASE_CONFIG, "max_consecutive_run_length_correctable": 2}
        out_looser = _classify_candidates(df, looser_config)
        assert bool(out_looser.iloc[0]["corrected"]) is True

    def test_empty_input_returns_empty_typed_frame(self):
        from src.pre_processing.A_3e2_outlier_correction import CANDIDATE_COLUMNS

        out = _classify_candidates(pd.DataFrame(columns=CANDIDATE_COLUMNS), BASE_CONFIG)
        assert out.empty


class TestApplyCorrectionsToYear:
    def _year_raw(self):
        return pd.DataFrame(
            [
                {
                    "exp_iso3": "DEU",
                    "imp_iso3": "USA",
                    "category": "HS72_core",
                    "exp_region": "EUR",
                    "imp_region": "USA",
                    "q": 1000.0,
                    "v": 1000.0,
                    "year": 2019,
                },
                {
                    "exp_iso3": "FRA",
                    "imp_iso3": "JPN",
                    "category": "rebar",
                    "exp_region": "EUR",
                    "imp_region": "JPN",
                    "q": 50.0,
                    "v": 50.0,
                    "year": 2019,
                },
            ]
        )

    def test_corrected_row_updates_only_q_and_v(self):
        df_year = self._year_raw()
        audit = pd.DataFrame(
            [
                {
                    "exp_iso3": "DEU",
                    "imp_iso3": "USA",
                    "category": "HS72_core",
                    "year": 2019,
                    "q_corrected": 100.0,
                    "v_corrected": 1000.0,
                }
            ]
        )

        out = apply_corrections_to_year(df_year, audit, 2019)

        corrected_row = out[out["exp_iso3"] == "DEU"].iloc[0]
        assert corrected_row["q"] == 100.0
        untouched_row = out[out["exp_iso3"] == "FRA"].iloc[0]
        assert untouched_row["q"] == 50.0
        assert list(out.columns) == list(df_year.columns)

    def test_row_absent_from_audit_is_untouched(self):
        df_year = self._year_raw()
        out = apply_corrections_to_year(
            df_year,
            pd.DataFrame(
                columns=["exp_iso3", "imp_iso3", "category", "year", "q_corrected", "v_corrected"]
            ),
            2019,
        )
        pd.testing.assert_frame_equal(out.reset_index(drop=True), df_year.reset_index(drop=True))


class TestCorrectOutliersForHsChapter:
    def _write_a3e_files(self, tmp_path, records_by_year, hs_chapter=72):
        input_dir = tmp_path / "A_3e_categorised_trade"
        input_dir.mkdir()
        for year, rows in records_by_year.items():
            df = pd.DataFrame(rows)
            df["year"] = year
            filename = (
                f"A_3e_categorised_bilateral_trade_and_transport_costs_iso3_"
                f"HS{hs_chapter}_Y{year}.parquet"
            )
            df.to_parquet(input_dir / filename, index=False, engine="pyarrow")
        return input_dir

    def test_end_to_end_correction_and_passthrough(self, tmp_path):
        base_row = lambda q, v: {  # noqa: E731
            "exp_iso3": "DEU",
            "imp_iso3": "USA",
            "category": "HS72_core",
            "exp_region": "EUR",
            "imp_region": "USA",
            "q": q,
            "v": v,
            "FOB value (US$)": v,
        }
        records_by_year = {y: [base_row(100.0, 100.0)] for y in range(2015, 2024)}
        records_by_year[2019] = [base_row(1000.0, 100.0)]

        input_dir = self._write_a3e_files(tmp_path, records_by_year)
        output_dir = tmp_path / "A_3e2_outlier_corrected_trade"

        result = correct_outliers_for_hs_chapter(
            input_dir, output_dir, hs_chapter=72, years=list(range(2015, 2024)), config=BASE_CONFIG
        )

        assert len(result["corrected_files"]) == 9
        corrected_2019 = pd.read_parquet(
            output_dir / "A_3e2_outlier_corrected_categorised_trade_iso3_HS72_Y2019.parquet",
            engine="pyarrow",
        )
        assert corrected_2019.loc[0, "q"] == pytest.approx(100.0)
        assert corrected_2019.loc[0, "v"] == pytest.approx(100.0)
        assert corrected_2019.loc[0, "FOB value (US$)"] == pytest.approx(
            100.0
        )  # untouched passthrough

    def test_every_requested_year_produces_a_file_even_with_zero_corrections(self, tmp_path):
        records_by_year = {
            y: [
                {
                    "exp_iso3": "DEU",
                    "imp_iso3": "USA",
                    "category": "HS72_core",
                    "q": 100.0,
                    "v": 100.0,
                }
            ]
            for y in range(2015, 2020)
        }
        input_dir = self._write_a3e_files(tmp_path, records_by_year)
        output_dir = tmp_path / "out"

        result = correct_outliers_for_hs_chapter(
            input_dir, output_dir, hs_chapter=72, years=list(range(2015, 2020)), config=BASE_CONFIG
        )

        assert len(result["corrected_files"]) == 5
        audit_df = pd.read_parquet(result["audit_log_file"], engine="pyarrow")
        assert audit_df.empty


class TestBuildAuditLog:
    def test_returns_empty_frame_when_no_files_found(self, tmp_path):
        out = build_audit_log(
            tmp_path / "does_not_exist", hs_chapter=72, years=[2020], config=BASE_CONFIG
        )
        assert out.empty
