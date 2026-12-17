import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_3d2_outlier_correction import (
    _classify_candidates,
    _compute_series_candidates,
    apply_corrections_to_year,
    build_audit_log,
    correct_outliers_for_hs_chapter,
)

# ---------------------------------------------------------------------------
# Shared test config -- deliberately smaller thresholds than the production
# defaults in config.yaml so synthetic series can stay tiny, while keeping the
# same shape/semantics.
# ---------------------------------------------------------------------------

BASE_CONFIG = {
    "price_ratio_threshold": 8.0,
    "clean_variable_max_deviation": 1.5,
    "min_history_years": 5,
    "min_reference_points": 3,
    "reference_window_years": 5,
    "require_both_calendar_neighbors_A3d": True,
    "max_consecutive_run_length_correctable": 1,
    "materiality_floor_usd_thousand": 50,
}


def _series_df(exp_iso3, imp_iso3, k, records, hs4=None):
    """records: list of (year, q, v) tuples for one (exp_iso3, imp_iso3, k) series."""
    hs4 = hs4 if hs4 is not None else k // 100
    return pd.DataFrame(
        [
            {
                "exp_iso3": exp_iso3,
                "imp_iso3": imp_iso3,
                "k": k,
                "hs4": hs4,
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
    """One fully-populated candidate row, with sane 'clean quantity_culprit' defaults."""
    row = {
        "exp_iso3": "DEU",
        "imp_iso3": "USA",
        "k": 720711,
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


# ---------------------------------------------------------------------------
# _compute_series_candidates
# ---------------------------------------------------------------------------


class TestComputeSeriesCandidates:
    def test_isolated_spike_flagged_with_clean_reference(self):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))  # quantity spikes 10x, value stays flat
        df = _series_df("DEU", "USA", 720711, records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert len(out) == 1
        row = out.iloc[0]
        assert row["year"] == 2019
        assert row["reference_price"] == pytest.approx(1.0)
        assert row["q_ratio"] == pytest.approx(10.0)
        assert row["v_ratio"] == pytest.approx(1.0)
        assert row["history_years"] == 9
        assert row["run_length"] == 1
        assert bool(row["neighbors_present"]) is True

    def test_two_year_run_reference_excludes_both_years(self):
        records = [(y, 100.0, 100.0) for y in range(2010, 2017) if y not in (2013, 2014)]
        records += [(2013, 1000.0, 100.0), (2014, 1000.0, 100.0)]
        df = _series_df("CAN", "EGY", 720719, records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert set(out["year"]) == {2013, 2014}
        for _, row in out.iterrows():
            # window for 2013 is [2011,2012,2013,2014,2015], excluding {2013,2014} -> {2011,2012,2015}
            # window for 2014 is [2012,2013,2014,2015,2016], excluding {2013,2014} -> {2012,2015,2016}
            # both reduced windows are pure, uncontaminated price=1.0 years
            assert row["reference_price"] == pytest.approx(1.0)
            assert row["run_length"] == 2

    def test_gap_year_excluded_from_window_not_treated_as_adjacent(self):
        # gap at 2010: series years are 2008, 2009, 2011, 2012, 2013(spike), 2014, 2015
        records = [
            (2008, 100.0, 100.0),
            (2009, 100.0, 100.0),
            (2011, 100.0, 100.0),
            (2012, 100.0, 100.0),
            (2013, 1000.0, 100.0),
            (2014, 100.0, 100.0),
            (2015, 100.0, 100.0),
        ]
        df = _series_df("DEU", "USA", 720711, records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert len(out) == 1
        row = out.iloc[0]
        # window for 2013 is calendar [2011,2012,2013,2014,2015], excluding {2013} -> 4 real points
        # 2009/2010/2008 must NOT be pulled in even though 2009 is "positionally adjacent" to 2011
        assert row["reference_price"] == pytest.approx(1.0)
        assert bool(row["neighbors_present"]) is True

    def test_gap_immediately_before_flagged_year_blocks_neighbor_gate(self):
        # gap at year-1 relative to the flagged year: 2012 is missing, spike at 2013
        records = [
            (2008, 100.0, 100.0),
            (2009, 100.0, 100.0),
            (2011, 100.0, 100.0),
            (2013, 1000.0, 100.0),
            (2014, 100.0, 100.0),
            (2015, 100.0, 100.0),
        ]
        df = _series_df("DEU", "USA", 720711, records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert len(out) == 1
        assert bool(out.iloc[0]["neighbors_present"]) is False

    def test_genuine_volume_growth_with_stable_price_never_flagged(self):
        # A real, large trade-volume increase where price stays constant must NOT be
        # mistaken for a data error -- this detector keys on price, not raw q/v level.
        records = [(y, 1.0, 1.0) for y in range(2015, 2020)] + [
            (y, 1000.0, 1000.0) for y in range(2020, 2025)
        ]
        df = _series_df("CHN", "IND", 720711, records)

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert out.empty

    def test_nan_and_zero_quantity_rows_excluded_from_candidacy_and_reference(self):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y not in (2019, 2020)]
        records.append(
            (2019, 0.0, 100.0)
        )  # BACI "quantity not reported" convention -- not priceable
        records.append((2020, 1000.0, 100.0))  # genuine spike, should still be caught
        df = _series_df("DEU", "USA", 720711, records)
        df.loc[df["year"] == 2019, "q"] = np.nan  # also exercise the NaN path directly

        out = _compute_series_candidates(df, hs_chapter=72, config=BASE_CONFIG)

        assert set(out["year"]) == {2020}
        row = out.iloc[0]
        # 2019 must not leak into the reference window as a phantom "price=inf/NaN" point
        assert row["reference_price"] == pytest.approx(1.0)
        assert row["history_years"] == 8  # 9 total rows minus the excluded 2019


# ---------------------------------------------------------------------------
# _classify_candidates
# ---------------------------------------------------------------------------


class TestClassifyCandidates:
    def test_quantity_culprit_is_corrected(self):
        df = pd.DataFrame([_candidate_row(q_ratio=10.0, v_ratio=1.1)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "quantity_culprit"
        assert bool(row["corrected"]) is True
        assert row["q_corrected"] == pytest.approx(row["v_raw"] / row["reference_price"])
        assert row["v_corrected"] == pytest.approx(row["v_raw"])
        assert row["reason_not_corrected"] is None

    def test_value_culprit_is_corrected(self):
        df = pd.DataFrame([_candidate_row(q_ratio=1.1, v_ratio=10.0)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "value_culprit"
        assert bool(row["corrected"]) is True
        assert row["v_corrected"] == pytest.approx(row["q_raw"] * row["reference_price"])
        assert row["q_corrected"] == pytest.approx(row["q_raw"])

    def test_both_move_is_not_corrected(self):
        df = pd.DataFrame([_candidate_row(q_ratio=10.0, v_ratio=10.0)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "both_move"
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "both_move"

    def test_ambiguous_middle_ground_is_other(self):
        # neither clearly off (>8x) nor clearly clean (<=1.5x) on either side
        df = pd.DataFrame([_candidate_row(q_ratio=3.0, v_ratio=3.0)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert row["bucket"] == "other"
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "other"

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

    def test_insufficient_reference_points_blocks_correction(self):
        df = pd.DataFrame([_candidate_row(reference_price=np.nan, ref_q=np.nan, ref_v=np.nan)])
        out = _classify_candidates(df, BASE_CONFIG)
        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "insufficient_reference_points"
        assert pd.isna(row["bucket"])

    def test_multi_year_run_excluded_by_default_but_correctable_via_config(self):
        df = pd.DataFrame([_candidate_row(run_length=2)])

        out_default = _classify_candidates(df, BASE_CONFIG)
        assert bool(out_default.iloc[0]["corrected"]) is False
        assert out_default.iloc[0]["reason_not_corrected"] == "multi_year_run_excluded"

        looser_config = {**BASE_CONFIG, "max_consecutive_run_length_correctable": 2}
        out_looser = _classify_candidates(df, looser_config)
        assert bool(out_looser.iloc[0]["corrected"]) is True

    def test_empty_input_returns_empty_typed_frame(self):
        from src.pre_processing.A_3d2_outlier_correction import CANDIDATE_COLUMNS

        out = _classify_candidates(pd.DataFrame(columns=CANDIDATE_COLUMNS), BASE_CONFIG)
        assert out.empty


# ---------------------------------------------------------------------------
# apply_corrections_to_year
# ---------------------------------------------------------------------------


class TestApplyCorrectionsToYear:
    def _year_raw(self):
        return pd.DataFrame(
            [
                {
                    "exp_iso3": "DEU",
                    "imp_iso3": "USA",
                    "k": 720711,
                    "hs4": 7207,
                    "exp_region": "EUR",
                    "imp_region": "USA",
                    "q": 1000.0,
                    "v": 1000.0,
                    "year": 2019,
                },
                {
                    "exp_iso3": "FRA",
                    "imp_iso3": "JPN",
                    "k": 720719,
                    "hs4": 7207,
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
                    "k": 720711,
                    "year": 2019,
                    "q_corrected": 100.0,
                    "v_corrected": 1000.0,
                }
            ]
        )

        out = apply_corrections_to_year(df_year, audit, 2019)

        corrected_row = out[out["exp_iso3"] == "DEU"].iloc[0]
        assert corrected_row["q"] == 100.0
        assert corrected_row["v"] == 1000.0
        untouched_row = out[out["exp_iso3"] == "FRA"].iloc[0]
        assert untouched_row["q"] == 50.0
        assert untouched_row["v"] == 50.0
        assert list(out.columns) == list(df_year.columns)

    def test_not_corrected_candidate_leaves_values_unchanged(self):
        df_year = self._year_raw()
        # convention: uncorrected candidates carry q_corrected==q_raw / v_corrected==v_raw
        audit = pd.DataFrame(
            [
                {
                    "exp_iso3": "DEU",
                    "imp_iso3": "USA",
                    "k": 720711,
                    "year": 2019,
                    "q_corrected": 1000.0,
                    "v_corrected": 1000.0,
                }
            ]
        )

        out = apply_corrections_to_year(df_year, audit, 2019)

        row = out[out["exp_iso3"] == "DEU"].iloc[0]
        assert row["q"] == 1000.0
        assert row["v"] == 1000.0

    def test_row_absent_from_audit_is_untouched(self):
        df_year = self._year_raw()
        out = apply_corrections_to_year(
            df_year,
            pd.DataFrame(
                columns=["exp_iso3", "imp_iso3", "k", "year", "q_corrected", "v_corrected"]
            ),
            2019,
        )
        pd.testing.assert_frame_equal(out.reset_index(drop=True), df_year.reset_index(drop=True))


# ---------------------------------------------------------------------------
# correct_outliers_for_hs_chapter (integration)
# ---------------------------------------------------------------------------


class TestCorrectOutliersForHsChapter:
    def _write_a3d_files(self, tmp_path, records_by_year, hs_chapter=72):
        input_dir = tmp_path / "A_3d_merged_trade"
        input_dir.mkdir()
        for year, rows in records_by_year.items():
            df = pd.DataFrame(rows)
            df["year"] = year
            filename = (
                f"A_3d_merged_bilateral_trade_with_transport_costs_iso3_"
                f"HS{hs_chapter}_Y{year}.parquet"
            )
            df.to_parquet(input_dir / filename, index=False, engine="pyarrow")
        return input_dir

    def test_end_to_end_correction_and_passthrough(self, tmp_path):
        base_row = lambda q, v: {  # noqa: E731
            "exp_iso3": "DEU",
            "imp_iso3": "USA",
            "k": 720711,
            "hs4": 7207,
            "exp_region": "EUR",
            "imp_region": "USA",
            "q": q,
            "v": v,
            "exp_region_atlas": "EUR_A",
            "imp_region_atlas": "USA_A",
        }
        records_by_year = {y: [base_row(100.0, 100.0)] for y in range(2015, 2024)}
        records_by_year[2019] = [base_row(1000.0, 100.0)]  # the spike

        input_dir = self._write_a3d_files(tmp_path, records_by_year)
        output_dir = tmp_path / "A_3d2_outlier_corrected_trade"

        result = correct_outliers_for_hs_chapter(
            input_dir, output_dir, hs_chapter=72, years=list(range(2015, 2024)), config=BASE_CONFIG
        )

        assert len(result["corrected_files"]) == 9
        assert result["audit_log_file"].exists()

        corrected_2019 = pd.read_parquet(
            output_dir / "A_3d2_outlier_corrected_bilateral_trade_iso3_HS72_Y2019.parquet",
            engine="pyarrow",
        )
        assert corrected_2019.loc[0, "q"] == pytest.approx(
            100.0
        )  # v_raw(100) / reference_price(1.0)
        assert corrected_2019.loc[0, "v"] == pytest.approx(100.0)
        assert corrected_2019.loc[0, "hs4"] == 7207  # untouched passthrough column

        corrected_2015 = pd.read_parquet(
            output_dir / "A_3d2_outlier_corrected_bilateral_trade_iso3_HS72_Y2015.parquet",
            engine="pyarrow",
        )
        assert corrected_2015.loc[0, "q"] == 100.0
        assert corrected_2015.loc[0, "v"] == 100.0

    def test_every_requested_year_produces_a_file_even_with_zero_corrections(self, tmp_path):
        records_by_year = {
            y: [{"exp_iso3": "DEU", "imp_iso3": "USA", "k": 720711, "q": 100.0, "v": 100.0}]
            for y in range(2015, 2020)
        }
        input_dir = self._write_a3d_files(tmp_path, records_by_year)
        output_dir = tmp_path / "out"

        result = correct_outliers_for_hs_chapter(
            input_dir, output_dir, hs_chapter=72, years=list(range(2015, 2020)), config=BASE_CONFIG
        )

        assert len(result["corrected_files"]) == 5
        audit_df = pd.read_parquet(result["audit_log_file"], engine="pyarrow")
        assert audit_df.empty

    def test_deterministic_across_repeated_runs(self, tmp_path):
        records_by_year = {
            y: [{"exp_iso3": "DEU", "imp_iso3": "USA", "k": 720711, "q": 100.0, "v": 100.0}]
            for y in range(2015, 2024)
            if y != 2019
        }
        records_by_year[2019] = [
            {"exp_iso3": "DEU", "imp_iso3": "USA", "k": 720711, "q": 1000.0, "v": 100.0}
        ]
        input_dir = self._write_a3d_files(tmp_path, records_by_year)

        result_a = correct_outliers_for_hs_chapter(
            input_dir,
            tmp_path / "out_a",
            hs_chapter=72,
            years=list(range(2015, 2024)),
            config=BASE_CONFIG,
        )
        result_b = correct_outliers_for_hs_chapter(
            input_dir,
            tmp_path / "out_b",
            hs_chapter=72,
            years=list(range(2015, 2024)),
            config=BASE_CONFIG,
        )

        audit_a = pd.read_parquet(result_a["audit_log_file"], engine="pyarrow")
        audit_b = pd.read_parquet(result_b["audit_log_file"], engine="pyarrow")
        pd.testing.assert_frame_equal(audit_a, audit_b)


class TestBuildAuditLog:
    def test_returns_empty_frame_when_no_files_found(self, tmp_path):
        out = build_audit_log(
            tmp_path / "does_not_exist", hs_chapter=72, years=[2020], config=BASE_CONFIG
        )
        assert out.empty
