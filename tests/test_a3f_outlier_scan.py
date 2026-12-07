import pandas as pd
import pytest

from src.pre_processing.A_3f_outlier_scan import (
    A3F_FILENAME_TEMPLATE,
    _compute_series_candidates,
    flag_percentile_outliers,
    scan_a3f_outliers,
    scan_a3f_outliers_all_region_types,
)

OUTLIER_CONFIG = {
    "price_ratio_threshold": 8.0,
    "reference_window_years": 5,
    "min_reference_points": 3,
}

TOP_DOWN_CONFIG = {
    "a3f_q_ratio_percentile": 90,
    "a3f_v_raw_materiality_percentile": 50,
    "a3f_v_ratio_percentile": 90,
    "a3f_q_raw_materiality_percentile": 50,
    "top_n_contributors": 5,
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


class TestComputeSeriesCandidates:
    def test_isolated_spike_flagged(self):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))
        df = _region_df("CAZ", "MEA", "HS72_core", records)

        out = _compute_series_candidates(
            df, ["exp_region", "imp_region", "category"], OUTLIER_CONFIG
        )

        assert len(out) == 1
        assert out.iloc[0]["year"] == 2019
        assert out.iloc[0]["q_ratio"] == pytest.approx(10.0)

    def test_no_candidates_returns_empty_typed_frame(self):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024)]
        df = _region_df("CAZ", "MEA", "HS72_core", records)

        out = _compute_series_candidates(
            df, ["exp_region", "imp_region", "category"], OUTLIER_CONFIG
        )

        assert out.empty
        assert "exp_region" in out.columns
        assert "imp_region" in out.columns


class TestFlagPercentileOutliers:
    def _mild_rows(self):
        # 8 mild rows spanning the price_ratio distribution (avoids a degenerate/tied
        # percentile) and giving q_raw/v_raw a real materiality distribution.
        return [
            {"price_ratio": 2.0 + i * 0.1, "v_raw": 50.0 + i * 5, "q_raw": 50.0 + i * 5}
            for i in range(8)
        ]

    def test_quantity_spike_pattern_flags_when_both_ratio_and_materiality_are_extreme(self):
        rows = self._mild_rows()
        rows.append({"price_ratio": 100.0, "v_raw": 1000.0, "q_raw": 50.0})
        df = pd.DataFrame(rows)

        out = flag_percentile_outliers(df, TOP_DOWN_CONFIG)

        assert bool(out.iloc[8]["flagged"]) is True

    def test_extreme_ratio_alone_is_not_enough_without_materiality(self):
        # Regression for the real-world case this fix addresses: a near-zero trade
        # flow can produce an astronomical ratio purely because the denominator is
        # tiny -- that must NOT qualify as a flagged cell without real materiality.
        # v_raw is tiny (fails quantity-spike materiality) and q_raw is only mild
        # (fails value-spike materiality too), so neither branch should fire even
        # though price_ratio itself is extreme.
        rows = self._mild_rows()
        rows.append({"price_ratio": 100.0, "v_raw": 1.0, "q_raw": 50.0})
        df = pd.DataFrame(rows)

        out = flag_percentile_outliers(df, TOP_DOWN_CONFIG)

        assert bool(out.iloc[8]["flagged"]) is False

    def test_value_spike_pattern_flags_via_q_raw_materiality(self):
        rows = self._mild_rows()
        rows.append({"price_ratio": 100.0, "v_raw": 1.0, "q_raw": 1000.0})
        df = pd.DataFrame(rows)

        out = flag_percentile_outliers(df, TOP_DOWN_CONFIG)

        assert bool(out.iloc[8]["flagged"]) is True

    def test_empty_input_returns_empty(self):
        df = pd.DataFrame(columns=["price_ratio", "q_raw", "v_raw"])
        out = flag_percentile_outliers(df, TOP_DOWN_CONFIG)
        assert out.empty


class TestScanA3fOutliers:
    def test_reads_production_file_and_returns_only_flagged_rows_with_region_type_tag(
        self, tmp_path
    ):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))
        df = _region_df("CAZ", "MEA", "HS72_core", records)
        # add a second, unflagged series so the percentile cut has a real population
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

        out = scan_a3f_outliers(
            model_inputs_dir,
            "REMIND",
            outlier_config=OUTLIER_CONFIG,
            top_down_config=TOP_DOWN_CONFIG,
        )

        assert not out.empty
        assert set(out["region_type"]) == {"REMIND"}
        assert "exp_region" in out.columns and "imp_region" in out.columns
        assert (out["exp_region"] == "CAZ").any()
        # p_ratio_c is informational only here (see TestPRatioC below for values) --
        # just confirm both columns are always present alongside the legacy q_ratio/v_ratio.
        assert "p_ratio_t" in out.columns
        assert "p_ratio_c" in out.columns

    def test_missing_file_returns_empty(self, tmp_path):
        out = scan_a3f_outliers(
            tmp_path, "REMIND", outlier_config=OUTLIER_CONFIG, top_down_config=TOP_DOWN_CONFIG
        )
        assert out.empty


class TestPRatioC:
    def test_p_ratio_c_computed_from_full_history_and_does_not_affect_flagging(self, tmp_path):
        # CAZ->MEA spikes in 2019 (price drops to 0.1 vs a series-normal price of 1.0).
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))
        df = _region_df("CAZ", "MEA", "HS72_core", records)
        # filler series so the percentile cut has a real population
        for i in range(9):
            more = _region_df(
                "CHN", "IND", "HS72_core", [(2015 + j, 50.0 + i, 50.0 + i) for j in range(9)]
            )
            df = pd.concat([df, more], ignore_index=True)
        # a single cross-country reference row: same category/year/exporter (CAZ), different
        # importer, priced normally (1.0) -- not itself a candidate (only one data point), but
        # part of the full priced history p_ratio_c must draw its reference from.
        ref_row = _region_df("CAZ", "EUR", "HS72_core", [(2019, 100.0, 100.0)])
        df = pd.concat([df, ref_row], ignore_index=True)

        model_inputs_dir = tmp_path / "model_inputs"
        model_inputs_dir.mkdir()
        df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="REMIND"),
            index=False,
            engine="pyarrow",
        )

        top_down_config = {**TOP_DOWN_CONFIG, "p_ratio_c_min_reference_countries": 1}
        out = scan_a3f_outliers(
            model_inputs_dir,
            "REMIND",
            outlier_config=OUTLIER_CONFIG,
            top_down_config=top_down_config,
        )

        spike_row = out[(out["exp_region"] == "CAZ") & (out["imp_region"] == "MEA")].iloc[0]
        assert spike_row["p_ratio_c"] == pytest.approx(10.0)
        assert spike_row["reference_countries"] == 1
        # the single-datapoint CAZ->EUR reference row is never itself flagged
        assert not ((out["exp_region"] == "CAZ") & (out["imp_region"] == "EUR")).any()

    def test_insufficient_reference_regions_leaves_p_ratio_c_nan(self, tmp_path):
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

        # default min_reference_countries (10) -- no other region shares this exporter/importer
        out = scan_a3f_outliers(
            model_inputs_dir,
            "REMIND",
            outlier_config=OUTLIER_CONFIG,
            top_down_config=TOP_DOWN_CONFIG,
        )

        spike_row = out[(out["exp_region"] == "CAZ") & (out["imp_region"] == "MEA")].iloc[0]
        assert pd.isna(spike_row["p_ratio_c"])
        assert spike_row["reference_countries"] == 0
        # p_ratio_c being undefined must not suppress the flag -- it's informational only
        assert not out.empty


class TestScanAllRegionTypes:
    def test_unions_across_region_types(self, tmp_path):
        records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2019]
        records.append((2019, 1000.0, 100.0))
        remind_df = _region_df("CAZ", "MEA", "HS72_core", records)
        for i in range(9):
            more = _region_df(
                "CHN", "IND", "HS72_core", [(2015 + j, 50.0 + i, 50.0 + i) for j in range(9)]
            )
            remind_df = pd.concat([remind_df, more], ignore_index=True)

        atlas_records = [(y, 100.0, 100.0) for y in range(2015, 2024) if y != 2020]
        atlas_records.append((2020, 100.0, 1000.0))
        atlas_df = _region_df("EUR_A", "USA_A", "HS73_core", atlas_records)
        for i in range(9):
            more = pd.DataFrame(
                [
                    {
                        "exp_region": "JPN_A",
                        "imp_region": "KOR_A",
                        "category": "HS73_core",
                        "q": 50.0 + i,
                        "v": 50.0 + i,
                        "year": 2015 + j,
                    }
                    for j in range(9)
                ]
            )
            atlas_df = pd.concat([atlas_df, more], ignore_index=True)

        model_inputs_dir = tmp_path / "model_inputs"
        model_inputs_dir.mkdir()
        remind_df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="REMIND"),
            index=False,
            engine="pyarrow",
        )
        # ATLAS file uses exp_region_atlas/imp_region_atlas column names in production;
        # rename before writing so get_region_columns("ATLAS") resolves correctly.
        atlas_df = atlas_df.rename(
            columns={"exp_region": "exp_region_atlas", "imp_region": "imp_region_atlas"}
        )
        atlas_df.to_parquet(
            model_inputs_dir / A3F_FILENAME_TEMPLATE.format(region_type="ATLAS"),
            index=False,
            engine="pyarrow",
        )

        out = scan_a3f_outliers_all_region_types(
            model_inputs_dir,
            region_types=["REMIND", "ATLAS"],
            outlier_config=OUTLIER_CONFIG,
            top_down_config=TOP_DOWN_CONFIG,
        )

        assert set(out["region_type"]) == {"REMIND", "ATLAS"}
