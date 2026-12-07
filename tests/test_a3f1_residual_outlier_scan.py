import numpy as np
import pandas as pd

from src.pre_processing.A_3f_outlier_scan import A3F_FILENAME_TEMPLATE
from src.pre_processing.A_3f1_residual_outlier_scan import (
    flag_residual_outliers_a3f,
    scan_a3f_residual_outliers,
    scan_a3f_residual_outliers_all_region_types,
)

OUTLIER_CONFIG = {
    "price_ratio_threshold": 8.0,
    "reference_window_years": 5,
    "min_reference_points": 3,
}

RESIDUAL_CONFIG = {
    "p_ratio_t_threshold": 5.0,
    "p_ratio_c_threshold": 5.0,
    "v_materiality_floor_usd_thousand": 500,
    "q_materiality_floor_tonnes": 500,
    "p_ratio_c_min_reference_countries": 1,
    "region_types": ["REMIND", "ATLAS"],
}


def _region_df(exp_region, imp_region, category, records):
    """records: list of (year, q, v) tuples."""
    return pd.DataFrame(
        [
            {
                "exp_region": exp_region,
                "imp_region": imp_region,
                "category": category,
                "q": q,
                "v": v,
                "year": year,
            }
            for year, q, v in records
        ]
    )


def _candidate_row(**overrides):
    row = {
        "price_ratio": 20.0,
        "p_ratio_c": 20.0,
        "v_raw": 2000.0,
        "q_raw": 2000.0,
    }
    row.update(overrides)
    return row


class TestFlagResidualOutliersA3f:
    def test_all_four_conditions_clear_flags_row(self):
        df = pd.DataFrame([_candidate_row()])
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is True

    def test_price_ratio_below_threshold_excludes(self):
        df = pd.DataFrame([_candidate_row(price_ratio=2.0)])
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_p_ratio_c_below_threshold_excludes(self):
        df = pd.DataFrame([_candidate_row(p_ratio_c=2.0)])
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_v_raw_below_materiality_floor_excludes(self):
        df = pd.DataFrame([_candidate_row(v_raw=100.0)])
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_q_raw_below_materiality_floor_excludes(self):
        df = pd.DataFrame([_candidate_row(q_raw=100.0)])
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_nan_p_ratio_c_excludes_not_crashes(self):
        df = pd.DataFrame([_candidate_row(p_ratio_c=np.nan)])
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert bool(out.iloc[0]["residual_flagged"]) is False

    def test_empty_input_returns_empty(self):
        df = pd.DataFrame(columns=list(_candidate_row().keys()))
        out = flag_residual_outliers_a3f(df, RESIDUAL_CONFIG)
        assert out.empty


class TestScanA3fResidualOutliers:
    def test_fixed_threshold_differs_from_percentile_flagging(self, tmp_path):
        """
        Regression proving this module uses FIXED absolute thresholds, not population
        percentiles: the same CAZ->MEA/2019 spike that A_3f_outlier_scan.scan_a3f_outliers
        (percentile-based, low materiality bar) WOULD flag has v_raw=100/q_raw=100 --
        far below this module's fixed 500/500 floors, so it must NOT be flagged here.
        """
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))
        df = _region_df("CAZ", "MEA", "HS72_core", records)
        for i in range(9):
            more = _region_df(
                "CHN", "IND", "HS72_core", [(2015 + j, 50.0 + i, 50.0 + i) for j in range(9)]
            )
            df = pd.concat([df, more], ignore_index=True)

        model_inputs_dir = tmp_path / "model_inputs"
        model_inputs_dir.mkdir()
        df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="REMIND"),
            index=False,
            engine="pyarrow",
        )

        out = scan_a3f_residual_outliers(
            model_inputs_dir,
            "REMIND",
            outlier_config=OUTLIER_CONFIG,
            residual_config=RESIDUAL_CONFIG,
        )

        assert out.empty

    def test_flags_when_materiality_floors_are_cleared(self, tmp_path):
        records = [(y, 1000.0, 1000.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 20000.0, 1000.0))
        df = _region_df("CAZ", "MEA", "HS72_core", records)
        for i in range(9):
            more = _region_df(
                "CHN", "IND", "HS72_core", [(2015 + j, 500.0 + i, 500.0 + i) for j in range(9)]
            )
            df = pd.concat([df, more], ignore_index=True)
        # cross-country reference row so p_ratio_c is defined (min_reference_countries=1)
        ref_row = _region_df("CAZ", "EUR", "HS72_core", [(2019, 1000.0, 1000.0)])
        df = pd.concat([df, ref_row], ignore_index=True)

        model_inputs_dir = tmp_path / "model_inputs"
        model_inputs_dir.mkdir()
        df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="REMIND"),
            index=False,
            engine="pyarrow",
        )

        out = scan_a3f_residual_outliers(
            model_inputs_dir,
            "REMIND",
            outlier_config=OUTLIER_CONFIG,
            residual_config=RESIDUAL_CONFIG,
        )

        assert not out.empty
        spike_row = out[(out["exp_region"] == "CAZ") & (out["imp_region"] == "MEA")].iloc[0]
        assert spike_row["region_type"] == "REMIND"
        assert spike_row["p_ratio_t"] > RESIDUAL_CONFIG["p_ratio_t_threshold"]
        assert spike_row["p_ratio_c"] > RESIDUAL_CONFIG["p_ratio_c_threshold"]

    def test_missing_file_returns_empty(self, tmp_path):
        out = scan_a3f_residual_outliers(
            tmp_path, "REMIND", outlier_config=OUTLIER_CONFIG, residual_config=RESIDUAL_CONFIG
        )
        assert out.empty


class TestScanAllRegionTypes:
    def test_unions_across_region_types(self, tmp_path):
        records = [(y, 1000.0, 1000.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 20000.0, 1000.0))
        remind_df = _region_df("CAZ", "MEA", "HS72_core", records)
        for i in range(9):
            more = _region_df(
                "CHN", "IND", "HS72_core", [(2015 + j, 500.0 + i, 500.0 + i) for j in range(9)]
            )
            remind_df = pd.concat([remind_df, more], ignore_index=True)
        remind_df = pd.concat(
            [remind_df, _region_df("CAZ", "EUR", "HS72_core", [(2019, 1000.0, 1000.0)])],
            ignore_index=True,
        )

        atlas_records = [(y, 1000.0, 1000.0) for y in range(2015, 2024) if y != 2020]
        atlas_records.append((2020, 1000.0, 20000.0))
        atlas_df = _region_df("EUR_A", "USA_A", "HS73_core", atlas_records)
        for i in range(9):
            more = pd.DataFrame(
                [
                    {
                        "exp_region": "JPN_A",
                        "imp_region": "KOR_A",
                        "category": "HS73_core",
                        "q": 500.0 + i,
                        "v": 500.0 + i,
                        "year": 2015 + j,
                    }
                    for j in range(9)
                ]
            )
            atlas_df = pd.concat([atlas_df, more], ignore_index=True)
        atlas_df = pd.concat(
            [
                atlas_df,
                pd.DataFrame(
                    [
                        {
                            "exp_region": "EUR_A",
                            "imp_region": "GLOBAL_A",
                            "category": "HS73_core",
                            "q": 1000.0,
                            "v": 1000.0,
                            "year": 2020,
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )

        model_inputs_dir = tmp_path / "model_inputs"
        model_inputs_dir.mkdir()
        remind_df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="REMIND"),
            index=False,
            engine="pyarrow",
        )
        atlas_df = atlas_df.rename(
            columns={"exp_region": "exp_region_atlas", "imp_region": "imp_region_atlas"}
        )
        atlas_df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="ATLAS"),
            index=False,
            engine="pyarrow",
        )

        out = scan_a3f_residual_outliers_all_region_types(
            model_inputs_dir,
            region_types=["REMIND", "ATLAS"],
            outlier_config=OUTLIER_CONFIG,
            residual_config=RESIDUAL_CONFIG,
        )

        assert set(out["region_type"]) == {"REMIND", "ATLAS"}
