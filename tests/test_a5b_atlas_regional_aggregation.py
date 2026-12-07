import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5b_ATLAS_regional_aggregation import (
    VALUE_COLS,
    aggregate_atlas_production,
)

REMIND_COLS = ["scenario", "Year", "remind_region"] + VALUE_COLS
FINAL_ATLAS_COLS = (
    ["scenario", "Year", "atlas_region"]
    + VALUE_COLS
    + ["DRI_Share", "SCRAP_Share", "BF_BOF_Share", "DRI_plus_BF_BOF_Share"]
)


def _remind_row(
    scenario, year, region, total, bf_bof, bf_bof_ccs, dri_h2, dri_ng, dri_ng_ccs, scrap
):
    """Build one REMIND row; Total_DRI_Steel/Total_BF_BOF_Steel are derived like A_5a does."""
    return {
        "scenario": scenario,
        "Year": year,
        "remind_region": region,
        "raw_steel_demand_mt": total,
        "BF_BOF": bf_bof,
        "BF_BOF_CCS": bf_bof_ccs,
        "DRI_H2_EAF": dri_h2,
        "DRI_NG_EAF": dri_ng,
        "DRI_NG_EAF_CCS": dri_ng_ccs,
        "SCRAP_EAF": scrap,
        "Total_DRI_Steel": dri_h2 + dri_ng + dri_ng_ccs,
        "Total_BF_BOF_Steel": bf_bof + bf_bof_ccs,
        "non_dri_steel_demand_mt": total - (dri_h2 + dri_ng + dri_ng_ccs),
    }


def _remind_df(rows):
    return pd.DataFrame(rows, columns=REMIND_COLS)


def _mfa_df(rows):
    """rows: list of (Time, Region, region, region_atlas, value_mt)."""
    return pd.DataFrame(rows, columns=["Time", "Region", "region", "region_atlas", "value_mt"])


def _write_parquets(tmp_path, remind_df, mfa_df):
    remind_file = tmp_path / "remind.parquet"
    mfa_file = tmp_path / "mfa.parquet"
    remind_df.to_parquet(remind_file, index=False)
    mfa_df.to_parquet(mfa_file, index=False)
    return remind_file, mfa_file


class TestSplitRegionWeighting:
    def test_atlas_region_spanning_two_remind_regions_weights_each_iso3_against_its_own_parent(
        self, tmp_path
    ):
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2025, "EUR", 100.0, 40.0, 0.0, 0.0, 0.0, 0.0, 60.0),
                _remind_row("NPi2025", 2025, "NEU", 50.0, 10.0, 0.0, 0.0, 0.0, 0.0, 40.0),
            ]
        )
        # ATLAS region "NEU" contains GBR (true REMIND parent EUR) plus NOR/CHE (true REMIND parent NEU)
        mfa = _mfa_df(
            [
                (2025, "GBR", "EUR", "NEU", 70.0),
                (2025, "NOR", "NEU", "NEU", 20.0),
                (2025, "CHE", "NEU", "NEU", 10.0),
                (2025, "DEU", "EUR", "EUR", 30.0),
            ]
        )
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"

        result = aggregate_atlas_production(
            str(remind_file), str(mfa_file), str(output_file), verbose=False
        )
        assert result is not None

        out = pd.read_parquet(output_file)
        neu_row = out[out["atlas_region"] == "NEU"].iloc[0]

        expected_total = (70.0 / 100.0) * 100.0 + (20.0 / 30.0) * 50.0 + (10.0 / 30.0) * 50.0
        assert neu_row["raw_steel_demand_mt"] == pytest.approx(expected_total)

        expected_bf_bof = (70.0 / 100.0) * 40.0 + (20.0 / 30.0) * 10.0 + (10.0 / 30.0) * 10.0
        assert neu_row["Total_BF_BOF_Steel"] == pytest.approx(expected_bf_bof)
        assert neu_row["BF_BOF_Share"] == pytest.approx(expected_bf_bof / expected_total)


class TestMassConservation:
    def test_sum_of_atlas_regions_equals_sum_of_remind_regions_for_every_value_col(self, tmp_path):
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2025, "EUR", 100.0, 40.0, 5.0, 3.0, 2.0, 1.0, 49.0),
                _remind_row("NPi2025", 2025, "OAS", 200.0, 80.0, 10.0, 6.0, 4.0, 2.0, 98.0),
            ]
        )
        mfa = _mfa_df(
            [
                (2025, "DEU", "EUR", "EUR", 60.0),
                (2025, "FRA", "EUR", "EUR", 40.0),
                (2025, "JPN", "OAS", "WAS", 50.0),
                (2025, "IDN", "OAS", "SEA", 150.0),
            ]
        )
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"

        aggregate_atlas_production(str(remind_file), str(mfa_file), str(output_file), verbose=False)
        out = pd.read_parquet(output_file)

        for col in VALUE_COLS:
            expected = remind[col].sum()
            assert out[col].sum() == pytest.approx(expected), f"mismatch on {col}"

    def test_non_dri_column_stays_equal_to_total_minus_dri_after_downscaling(self, tmp_path):
        """The MFA weights are linear, so the ATLAS-level non-DRI column must still equal
        raw_steel_demand_mt - Total_DRI_Steel for every ATLAS region."""
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2050, "EUR", 100.0, 30.0, 5.0, 3.0, 20.0, 10.0, 32.0),
                _remind_row("NPi2025", 2050, "OAS", 200.0, 80.0, 10.0, 6.0, 40.0, 20.0, 44.0),
            ]
        )
        mfa = _mfa_df(
            [
                (2050, "DEU", "EUR", "EUR", 60.0),
                (2050, "FRA", "EUR", "EUR", 40.0),
                (2050, "JPN", "OAS", "WAS", 50.0),
                (2050, "IDN", "OAS", "SEA", 150.0),
            ]
        )
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"
        aggregate_atlas_production(str(remind_file), str(mfa_file), str(output_file), verbose=False)
        out = pd.read_parquet(output_file)

        identity = out["raw_steel_demand_mt"] - out["Total_DRI_Steel"]
        assert (identity - out["non_dri_steel_demand_mt"]).abs().max() < 1e-9


class TestWorldRowExcluded:
    def test_world_row_never_leaks_into_output(self, tmp_path):
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2025, "EUR", 100.0, 40.0, 0.0, 0.0, 0.0, 0.0, 60.0),
                _remind_row("NPi2025", 2025, "World", 99999.0, 99999.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            ]
        )
        mfa = _mfa_df([(2025, "DEU", "EUR", "EUR", 100.0)])
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"
        output_iso3_file = tmp_path / "out_iso3.parquet"

        aggregate_atlas_production(
            str(remind_file),
            str(mfa_file),
            str(output_file),
            output_iso3_file=str(output_iso3_file),
            verbose=False,
        )
        out = pd.read_parquet(output_file)
        iso3_out = pd.read_parquet(output_iso3_file)

        assert "World" not in out["atlas_region"].values
        assert "World" not in iso3_out["remind_region"].values
        assert out["raw_steel_demand_mt"].sum() == pytest.approx(100.0)


class TestYearExtrapolation:
    def test_year_beyond_mfa_range_holds_last_available_weights(self, tmp_path, capsys):
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2100, "EUR", 100.0, 40.0, 0.0, 0.0, 0.0, 0.0, 60.0),
                _remind_row("NPi2025", 2110, "EUR", 200.0, 80.0, 0.0, 0.0, 0.0, 0.0, 120.0),
            ]
        )
        mfa = _mfa_df(
            [
                (2100, "DEU", "EUR", "EUR", 70.0),
                (2100, "FRA", "EUR", "EUR", 30.0),
            ]
        )
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"
        output_iso3_file = tmp_path / "out_iso3.parquet"

        aggregate_atlas_production(
            str(remind_file),
            str(mfa_file),
            str(output_file),
            output_iso3_file=str(output_iso3_file),
            verbose=True,
        )
        iso3_out = pd.read_parquet(output_iso3_file)

        deu_2100 = iso3_out[(iso3_out["iso3"] == "DEU") & (iso3_out["Year"] == 2100)].iloc[0]
        deu_2110 = iso3_out[(iso3_out["iso3"] == "DEU") & (iso3_out["Year"] == 2110)].iloc[0]

        assert deu_2100["weight"] == pytest.approx(0.7)
        assert deu_2110["weight"] == pytest.approx(0.7)
        assert deu_2100["raw_steel_demand_mt"] == pytest.approx(70.0)
        assert deu_2110["raw_steel_demand_mt"] == pytest.approx(0.7 * 200.0)

        captured = capsys.readouterr()
        assert "exceed MFA range" in captured.out


class TestZeroDenominatorGuard:
    def test_zero_mfa_total_produces_nan_not_crash_and_leaves_other_regions_intact(
        self, tmp_path, capsys
    ):
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2025, "EUR", 100.0, 40.0, 0.0, 0.0, 0.0, 0.0, 60.0),
                _remind_row("NPi2025", 2025, "OAS", 200.0, 80.0, 0.0, 0.0, 0.0, 0.0, 120.0),
            ]
        )
        mfa = _mfa_df(
            [
                (2025, "DEU", "EUR", "EUR", 0.0),  # entire EUR region has zero MFA demand
                (2025, "JPN", "OAS", "JPN", 100.0),
            ]
        )
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"

        result = aggregate_atlas_production(
            str(remind_file), str(mfa_file), str(output_file), verbose=True
        )
        assert result is not None

        out = pd.read_parquet(output_file)
        eur_row = out[out["atlas_region"] == "EUR"].iloc[0]
        jpn_row = out[out["atlas_region"] == "JPN"].iloc[0]

        assert np.isnan(eur_row["raw_steel_demand_mt"])
        assert jpn_row["raw_steel_demand_mt"] == pytest.approx(200.0)

        captured = capsys.readouterr()
        assert "zero MFA denominator" in captured.out


class TestKoreaUsesTrueRemindRegionNotJapanOverride:
    def test_korea_weighted_against_oas_not_jpn(self, tmp_path):
        remind = _remind_df(
            [
                _remind_row("NPi2025", 2025, "OAS", 200.0, 80.0, 0.0, 0.0, 0.0, 0.0, 120.0),
                _remind_row("NPi2025", 2025, "JPN", 50.0, 45.0, 0.0, 0.0, 0.0, 0.0, 5.0),
            ]
        )
        # KOR's true REMIND region is OAS; its ATLAS bucket is its own "KOR" region
        mfa = _mfa_df(
            [
                (2025, "KOR", "OAS", "KOR", 40.0),
                (2025, "IDN", "OAS", "IDN", 160.0),
            ]
        )
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"

        aggregate_atlas_production(str(remind_file), str(mfa_file), str(output_file), verbose=False)
        out = pd.read_parquet(output_file)
        kor_row = out[out["atlas_region"] == "KOR"].iloc[0]

        # KOR's weight is 40/200 against OAS's total, NOT against JPN's total/trajectory
        assert kor_row["raw_steel_demand_mt"] == pytest.approx((40.0 / 200.0) * 200.0)
        assert kor_row["BF_BOF_Share"] == pytest.approx(80.0 / 200.0)  # OAS's BF_BOF_Share
        assert kor_row["BF_BOF_Share"] != pytest.approx(45.0 / 50.0)  # NOT JPN's BF_BOF_Share


class TestIso3IntermediateFile:
    def test_iso3_file_written_with_expected_columns(self, tmp_path):
        remind = _remind_df(
            [_remind_row("NPi2025", 2025, "EUR", 100.0, 40.0, 0.0, 0.0, 0.0, 0.0, 60.0)]
        )
        mfa = _mfa_df([(2025, "DEU", "EUR", "EUR", 100.0)])
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"
        output_iso3_file = tmp_path / "out_iso3.parquet"

        aggregate_atlas_production(
            str(remind_file),
            str(mfa_file),
            str(output_file),
            output_iso3_file=str(output_iso3_file),
            verbose=False,
        )

        assert output_iso3_file.exists()
        iso3_out = pd.read_parquet(output_iso3_file)
        expected_cols = [
            "scenario",
            "Year",
            "iso3",
            "remind_region",
            "atlas_region",
            "weight",
        ] + VALUE_COLS
        assert list(iso3_out.columns) == expected_cols


class TestOutputColumnsExact:
    def test_atlas_output_has_exactly_the_expected_columns(self, tmp_path):
        remind = _remind_df(
            [_remind_row("NPi2025", 2025, "EUR", 100.0, 40.0, 0.0, 0.0, 0.0, 0.0, 60.0)]
        )
        mfa = _mfa_df([(2025, "DEU", "EUR", "EUR", 100.0)])
        remind_file, mfa_file = _write_parquets(tmp_path, remind, mfa)
        output_file = tmp_path / "out.parquet"

        aggregate_atlas_production(str(remind_file), str(mfa_file), str(output_file), verbose=False)
        out = pd.read_parquet(output_file)

        assert list(out.columns) == FINAL_ATLAS_COLS
        assert "remind_region" not in out.columns
