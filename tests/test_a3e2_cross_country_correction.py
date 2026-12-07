import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_3e2_cross_country_correction import (
    _apply_cross_country_gate,
    build_audit_log,
    correct_outliers_for_hs_chapter,
)

OUTLIER_CONFIG = {
    "price_ratio_threshold": 8.0,
    "clean_variable_max_deviation": 1.5,
    "min_history_years": 5,
    "min_reference_points": 3,
    "reference_window_years": 5,
    "require_both_calendar_neighbors_A3e": True,
    "max_consecutive_run_length_correctable": 1,
    "materiality_floor_usd_thousand": 50,
}

CROSS_COUNTRY_CONFIG = {
    "p_ratio_t_threshold": 10.0,
    "p_ratio_c_threshold": 10.0,
    "min_reference_countries": 10,
}


def _audit_row(**overrides):
    row = {
        "exp_iso3": "DEU",
        "imp_iso3": "USA",
        "category": "ccast",
        "hs_chapter": 72,
        "year": 2019,
        "q_raw": 1000.0,
        "v_raw": 1000.0,
        "reference_price": 10.0,
        "ref_q": 100.0,
        "ref_v": 1000.0,
        "price_ratio": 50.0,
        "q_ratio": 50.0,
        "v_ratio": 1.0,
        "history_years": 10,
        "run_length": 1,
        "neighbors_present": True,
        "bucket": "quantity_culprit",
        "corrected": True,
        "q_corrected": 100.0,
        "v_corrected": 1000.0,
        "reason_not_corrected": None,
    }
    row.update(overrides)
    return row


class TestApplyCrossCountryGate:
    def test_both_ratios_clear_with_enough_countries_stays_corrected(self):
        audit_df = pd.DataFrame([_audit_row(price_ratio=50.0)])
        candidates_with_pc = pd.DataFrame([{"p_ratio_c": 20.0, "reference_countries": 15}])

        out = _apply_cross_country_gate(audit_df, candidates_with_pc, CROSS_COUNTRY_CONFIG)

        assert bool(out.iloc[0]["corrected"]) is True
        assert out.iloc[0]["reason_not_corrected"] is None
        assert out.iloc[0]["p_ratio_c"] == pytest.approx(20.0)
        assert out.iloc[0]["reference_countries"] == 15

    def test_insufficient_reference_countries_demotes(self):
        audit_df = pd.DataFrame([_audit_row(price_ratio=50.0)])
        candidates_with_pc = pd.DataFrame([{"p_ratio_c": np.nan, "reference_countries": 4}])

        out = _apply_cross_country_gate(audit_df, candidates_with_pc, CROSS_COUNTRY_CONFIG)

        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "insufficient_reference_countries"
        assert row["q_corrected"] == pytest.approx(row["q_raw"])
        assert row["v_corrected"] == pytest.approx(row["v_raw"])

    def test_p_ratio_c_below_threshold_demotes(self):
        # enough reference countries, but the cross-country ratio itself is mild --
        # e.g. a genuine market-wide price move that year (p_ratio_t alone would have
        # flagged it, but other countries paid/charged a similar price too).
        audit_df = pd.DataFrame([_audit_row(price_ratio=50.0)])
        candidates_with_pc = pd.DataFrame([{"p_ratio_c": 2.0, "reference_countries": 15}])

        out = _apply_cross_country_gate(audit_df, candidates_with_pc, CROSS_COUNTRY_CONFIG)

        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "p_ratio_c_below_threshold"

    def test_refined_p_ratio_t_below_threshold_demotes(self):
        audit_df = pd.DataFrame([_audit_row(price_ratio=5.0)])  # refined value dropped below 10
        candidates_with_pc = pd.DataFrame([{"p_ratio_c": 20.0, "reference_countries": 15}])

        out = _apply_cross_country_gate(audit_df, candidates_with_pc, CROSS_COUNTRY_CONFIG)

        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "p_ratio_t_below_threshold"

    def test_already_rejected_row_is_never_reopened(self):
        audit_df = pd.DataFrame([_audit_row(corrected=False, reason_not_corrected="both_move")])
        candidates_with_pc = pd.DataFrame([{"p_ratio_c": 20.0, "reference_countries": 15}])

        out = _apply_cross_country_gate(audit_df, candidates_with_pc, CROSS_COUNTRY_CONFIG)

        row = out.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "both_move"

    def test_empty_input_returns_empty(self):
        audit_df = pd.DataFrame(columns=list(_audit_row().keys()))
        candidates_with_pc = pd.DataFrame(columns=["p_ratio_c", "reference_countries"])

        out = _apply_cross_country_gate(audit_df, candidates_with_pc, CROSS_COUNTRY_CONFIG)

        assert out.empty


class TestBuildAuditLogIntegration:
    def _write_a3e_files(self, tmp_path, records_by_year, hs_chapter=72):
        input_dir = tmp_path / "A_3e_categorised_trade"
        input_dir.mkdir(exist_ok=True)
        for year, rows in records_by_year.items():
            df = pd.DataFrame(rows)
            df["year"] = year
            filename = f"A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs_chapter}_Y{year}.parquet"
            df.to_parquet(input_dir / filename, index=False, engine="pyarrow")
        return input_dir

    def test_flagged_and_corrected_with_enough_reference_countries(self, tmp_path):
        # DEU->USA "ccast": normal price ~10 every year except 2019, where quantity
        # spikes 100x while value stays flat (price collapses to ~0.1) -- a clean
        # quantity_culprit under the existing bucket logic. Reference countries: 5
        # other importers for DEU + 6 other exporters for USA, all at the SAME normal
        # price (~10) in 2019 -- so p_ratio_c is also extreme (~100x), confirming the
        # temporal signal cross-sectionally.
        records_by_year = {}
        for y in range(2015, 2024):
            rows = [
                {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            ]
            records_by_year[y] = rows

        records_by_year[2019] = [
            {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 10000.0, "v": 1000.0}
        ]
        # reference countries only needed in the flagged year
        reference_rows = [
            {"exp_iso3": "DEU", "imp_iso3": f"IMP{i}", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(5)
        ] + [
            {"exp_iso3": f"EXP{i}", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(6)
        ]
        records_by_year[2019] = records_by_year[2019] + reference_rows

        input_dir = self._write_a3e_files(tmp_path, records_by_year)

        audit_df = build_audit_log(
            input_dir,
            hs_chapter=72,
            years=list(range(2015, 2024)),
            outlier_config=OUTLIER_CONFIG,
            cross_country_config=CROSS_COUNTRY_CONFIG,
        )

        target = audit_df[
            (audit_df["exp_iso3"] == "DEU")
            & (audit_df["imp_iso3"] == "USA")
            & (audit_df["year"] == 2019)
        ]
        assert len(target) == 1
        row = target.iloc[0]
        assert bool(row["corrected"]) is True
        assert row["reference_countries"] >= 10

    def test_flagged_but_insufficient_reference_countries(self, tmp_path):
        records_by_year = {}
        for y in range(2015, 2024):
            records_by_year[y] = [
                {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            ]

        # same temporal spike, but only 3 reference countries this time (< 10 required)
        reference_rows = [
            {"exp_iso3": "DEU", "imp_iso3": f"IMP{i}", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(2)
        ] + [
            {"exp_iso3": f"EXP{i}", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(1)
        ]
        records_by_year[2019] = [
            {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 10000.0, "v": 1000.0}
        ] + reference_rows

        input_dir = self._write_a3e_files(tmp_path, records_by_year)

        audit_df = build_audit_log(
            input_dir,
            hs_chapter=72,
            years=list(range(2015, 2024)),
            outlier_config=OUTLIER_CONFIG,
            cross_country_config=CROSS_COUNTRY_CONFIG,
        )

        target = audit_df[
            (audit_df["exp_iso3"] == "DEU")
            & (audit_df["imp_iso3"] == "USA")
            & (audit_df["year"] == 2019)
        ]
        assert len(target) == 1
        row = target.iloc[0]
        assert bool(row["corrected"]) is False
        assert row["reason_not_corrected"] == "insufficient_reference_countries"

    def test_no_candidates_returns_empty(self, tmp_path):
        records_by_year = {
            y: [
                {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            ]
            for y in range(2015, 2024)
        }
        input_dir = self._write_a3e_files(tmp_path, records_by_year)

        audit_df = build_audit_log(
            input_dir,
            hs_chapter=72,
            years=list(range(2015, 2024)),
            outlier_config=OUTLIER_CONFIG,
            cross_country_config=CROSS_COUNTRY_CONFIG,
        )

        assert audit_df.empty


class TestCorrectOutliersForHsChapter:
    def _write_a3e_files(self, tmp_path, records_by_year, hs_chapter=72):
        input_dir = tmp_path / "A_3e_categorised_trade"
        input_dir.mkdir(exist_ok=True)
        for year, rows in records_by_year.items():
            df = pd.DataFrame(rows)
            df["year"] = year
            filename = f"A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs_chapter}_Y{year}.parquet"
            df.to_parquet(input_dir / filename, index=False, engine="pyarrow")
        return input_dir

    def test_writes_corrected_files_and_audit_log(self, tmp_path):
        records_by_year = {}
        for y in range(2015, 2024):
            records_by_year[y] = [
                {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            ]

        reference_rows = [
            {"exp_iso3": "DEU", "imp_iso3": f"IMP{i}", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(5)
        ] + [
            {"exp_iso3": f"EXP{i}", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(6)
        ]
        records_by_year[2019] = [
            {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 10000.0, "v": 1000.0}
        ] + reference_rows

        input_dir = self._write_a3e_files(tmp_path, records_by_year)
        output_dir = tmp_path / "A_3e2_cross_country_corrected_trade"

        result = correct_outliers_for_hs_chapter(
            input_dir,
            output_dir,
            hs_chapter=72,
            years=list(range(2015, 2024)),
            outlier_config=OUTLIER_CONFIG,
            cross_country_config=CROSS_COUNTRY_CONFIG,
        )

        assert len(result["corrected_files"]) == 9
        assert result["audit_log_file"].exists()

        corrected_2019 = pd.read_parquet(
            output_dir / "A_3e2_cross_country_corrected_categorised_trade_iso3_HS72_Y2019.parquet",
            engine="pyarrow",
        )
        target_row = corrected_2019[
            (corrected_2019["exp_iso3"] == "DEU") & (corrected_2019["imp_iso3"] == "USA")
        ].iloc[0]
        # q_corrected = v_raw / reference_price = 1000 / 10 = 100
        assert target_row["q"] == pytest.approx(100.0)
        assert target_row["v"] == pytest.approx(1000.0)
