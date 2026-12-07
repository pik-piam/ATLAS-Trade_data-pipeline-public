import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5b_REMIND_regional_aggregation import combine_scenario_files


def _a5a_frame(rows):
    """rows: list of (region, year, total, bf_bof, bf_bof_ccs, dri_h2, dri_ng, dri_ng_ccs, scrap)."""
    out = []
    for region, year, total, bf, bf_ccs, h2, ng, ng_ccs, scrap in rows:
        total_dri = np.nansum([h2, ng, ng_ccs])
        total_bf = bf + bf_ccs
        out.append(
            {
                "Region": region,
                "Year": year,
                "Total_Steel": total,
                "BF_BOF": bf,
                "BF_BOF_CCS": bf_ccs,
                "DRI_H2_EAF": h2,
                "DRI_NG_EAF": ng,
                "DRI_NG_EAF_CCS": ng_ccs,
                "SCRAP_EAF": scrap,
                "Total_DRI_Steel": total_dri,
                "Total_BF_BOF_Steel": total_bf,
                "DRI_Share": total_dri / total,
                "SCRAP_Share": scrap / total,
                "BF_BOF_Share": total_bf / total,
            }
        )
    return pd.DataFrame(out)


def _combine(tmp_path, rows):
    scenario_file = tmp_path / "A_5a_steel_data_PkBudg1000.parquet"
    _a5a_frame(rows).to_parquet(scenario_file)
    output_file = tmp_path / "combined.parquet"
    result = combine_scenario_files([str(scenario_file)], str(output_file), verbose=False)
    assert result is not None
    return pd.read_parquet(output_file)


class TestNonDriSteelDemand:
    def test_equals_total_minus_the_three_dri_columns(self, tmp_path):
        out = _combine(
            tmp_path,
            [("AAA", 2050, 100.0, 40.0, 5.0, 10.0, 8.0, 2.0, 35.0)],  # DRI = 20, non-DRI = 80
        )
        assert out["non_dri_steel_demand_mt"].iloc[0] == pytest.approx(80.0)
        # ...which is BF_BOF + BF_BOF_CCS + SCRAP_EAF
        assert out["non_dri_steel_demand_mt"].iloc[0] == pytest.approx(40.0 + 5.0 + 35.0)

    def test_total_is_left_untouched_and_column_is_last_in_schema(self, tmp_path):
        out = _combine(tmp_path, [("AAA", 2050, 100.0, 40.0, 5.0, 10.0, 8.0, 2.0, 35.0)])
        assert out["raw_steel_demand_mt"].iloc[0] == pytest.approx(100.0)
        assert out.columns[-1] == "non_dri_steel_demand_mt"

    def test_no_dri_means_non_dri_equals_total(self, tmp_path):
        out = _combine(tmp_path, [("AAA", 2025, 100.0, 60.0, 0.0, 0.0, 0.0, 0.0, 40.0)])
        assert out["non_dri_steel_demand_mt"].iloc[0] == pytest.approx(100.0)

    def test_missing_dri_leaf_values_count_as_zero(self, tmp_path):
        out = _combine(tmp_path, [("AAA", 2025, 100.0, 60.0, 0.0, np.nan, np.nan, np.nan, 40.0)])
        assert out["non_dri_steel_demand_mt"].iloc[0] == pytest.approx(100.0)

    def test_float_noise_where_dri_is_the_whole_total_never_goes_negative(self, tmp_path):
        out = _combine(tmp_path, [("AAA", 2100, 100.0, 0.0, 0.0, 50.0, 30.0, 20.0000000001, 0.0)])
        assert out["non_dri_steel_demand_mt"].iloc[0] == 0.0
