import numpy as np
import pandas as pd

from src.pre_processing.A_3e1_residual_outlier_scan import (
    flag_residual_outliers,
    scan_residual_outliers_for_hs_chapter,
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

RESIDUAL_CONFIG = {
    "p_ratio_t_threshold": 100.0,
    "p_ratio_c_threshold": 100.0,
    "v_materiality_floor_usd_thousand": 500,
    "q_materiality_floor_tonnes": 1000,
}


def _audit_row(**overrides):
    row = {
        "exp_iso3": "DEU",
        "imp_iso3": "USA",
        "category": "ccast",
        "hs_chapter": 72,
        "year": 2019,
        "q_raw": 2000.0,
        "v_raw": 2000.0,
        "reference_price": 10.0,
        "ref_q": 100.0,
        "ref_v": 1000.0,
        "price_ratio": 200.0,
        "p_ratio_c": 200.0,
        "reference_countries": 15,
        "q_ratio": 200.0,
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


class TestFlagResidualOutliers:
    def test_all_four_conditions_clear_flags_row(self):
        audit_df = pd.DataFrame([_audit_row()])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is True

    def test_price_ratio_below_threshold_excludes(self):
        audit_df = pd.DataFrame([_audit_row(price_ratio=50.0)])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_p_ratio_c_below_threshold_excludes(self):
        audit_df = pd.DataFrame([_audit_row(p_ratio_c=50.0)])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_v_raw_below_materiality_floor_excludes(self):
        audit_df = pd.DataFrame([_audit_row(v_raw=100.0)])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_q_raw_below_materiality_floor_excludes(self):
        audit_df = pd.DataFrame([_audit_row(q_raw=100.0)])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_nan_p_ratio_c_excludes_not_crashes(self):
        # insufficient reference countries -> p_ratio_c undefined (NaN); must not flag
        audit_df = pd.DataFrame([_audit_row(p_ratio_c=np.nan, reference_countries=2)])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_flags_regardless_of_corrected_outcome(self):
        # this is the point of the module: a row the correction stage declined to fix
        # (e.g. excluded run length, both_move, insufficient reference points) must
        # still be flagged here if it clears all four raw thresholds
        audit_df = pd.DataFrame([_audit_row(corrected=False, reason_not_corrected="both_move")])
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is True

    def test_empty_input_returns_empty(self):
        audit_df = pd.DataFrame(columns=list(_audit_row().keys()))
        out = flag_residual_outliers(audit_df, RESIDUAL_CONFIG)
        assert out.empty


class TestScanResidualOutliersForHsChapter:
    def _write_a3e_files(self, tmp_path, records_by_year, hs_chapter=72):
        input_dir = tmp_path / "A_3e_categorised_trade"
        input_dir.mkdir(exist_ok=True)
        for year, rows in records_by_year.items():
            df = pd.DataFrame(rows)
            df["year"] = year
            filename = f"A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs_chapter}_Y{year}.parquet"
            df.to_parquet(input_dir / filename, index=False, engine="pyarrow")
        return input_dir

    def test_still_bad_row_surfaces_as_side_report_only(self, tmp_path):
        records_by_year = {
            y: [
                {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            ]
            for y in range(2015, 2024)
        }
        # both q AND v move far off-trend together (price 20x, q 10x) -> bucket
        # "both_move" (neither field alone stays within clean_variable_max_deviation),
        # which _classify_candidates NEVER auto-corrects. So corrected=False upstream
        # for a reason unrelated to materiality/ratio size -- but raw price_ratio,
        # p_ratio_c, v_raw, q_raw all still comfortably clear the residual bar, proving
        # this scan flags regardless of the upstream corrected/reason outcome.
        reference_rows = [
            {"exp_iso3": "DEU", "imp_iso3": f"IMP{i}", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(5)
        ] + [
            {"exp_iso3": f"EXP{i}", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            for i in range(6)
        ]
        records_by_year[2019] = [
            {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 1000.0, "v": 200000.0}
        ] + reference_rows

        input_dir = self._write_a3e_files(tmp_path, records_by_year)
        output_dir = tmp_path / "A_3e1_residual_outliers"

        result = scan_residual_outliers_for_hs_chapter(
            input_dir,
            output_dir,
            hs_chapter=72,
            years=list(range(2015, 2024)),
            outlier_config=OUTLIER_CONFIG,
            cross_country_config=CROSS_COUNTRY_CONFIG,
            residual_config={
                "p_ratio_t_threshold": 5.0,
                "p_ratio_c_threshold": 5.0,
                "v_materiality_floor_usd_thousand": 500,
                "q_materiality_floor_tonnes": 500,
            },
        )

        assert result["n_flagged"] >= 1
        flagged_df = pd.read_parquet(result["flagged_file"], engine="pyarrow")
        target = flagged_df[
            (flagged_df["exp_iso3"] == "DEU")
            & (flagged_df["imp_iso3"] == "USA")
            & (flagged_df["year"] == 2019)
        ]
        assert len(target) == 1
        assert target.iloc[0]["bucket"] == "both_move"
        assert bool(target.iloc[0]["corrected"]) is False
        # side report only -- production A_3e input directory must be untouched
        assert (
            input_dir
            / "A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS72_Y2019.parquet"
        ).exists()

    def test_clean_series_flags_nothing(self, tmp_path):
        records_by_year = {
            y: [
                {"exp_iso3": "DEU", "imp_iso3": "USA", "category": "ccast", "q": 100.0, "v": 1000.0}
            ]
            for y in range(2015, 2024)
        }
        input_dir = self._write_a3e_files(tmp_path, records_by_year)
        output_dir = tmp_path / "A_3e1_residual_outliers"

        result = scan_residual_outliers_for_hs_chapter(
            input_dir,
            output_dir,
            hs_chapter=72,
            years=list(range(2015, 2024)),
            outlier_config=OUTLIER_CONFIG,
            cross_country_config=CROSS_COUNTRY_CONFIG,
            residual_config=RESIDUAL_CONFIG,
        )

        assert result["n_flagged"] == 0
