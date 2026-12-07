import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_7b_steel_iq_CO2_intensity import compute_steel_iq_co2_intensity

REGION_COL = "ATLAS_CODE"
CSV_COLS = [
    "mode",
    REGION_COL,
    "furnace_group_id",
    "capacity_kt_y",
    "CO2_total_per_t",
    "year",
    "sim_run",
]


def _row(mode, region, furnace_group_id, capacity_kt_y, co2_total_per_t, year=2026, sim_run="run1"):
    return {
        "mode": mode,
        REGION_COL: region,
        "furnace_group_id": furnace_group_id,
        "capacity_kt_y": capacity_kt_y,
        "CO2_total_per_t": co2_total_per_t,
        "year": year,
        "sim_run": sim_run,
    }


def _write_csv(tmp_path, rows):
    df = pd.DataFrame(rows, columns=CSV_COLS)
    csv_file = tmp_path / "a11a_merged.csv"
    df.to_csv(csv_file, index=False)
    return csv_file


class TestWeightedMean:
    def test_two_plants_known_weighted_mean(self, tmp_path):
        csv_file = _write_csv(
            tmp_path,
            [
                _row("steel-iq_baseline_2026", "EUR", "F1", 100.0, 2.0),
                _row("steel-iq_baseline_2026", "EUR", "F2", 300.0, 1.0),
            ],
        )
        result = compute_steel_iq_co2_intensity(csv_file, "ATLAS", "combined", verbose=False)
        assert result is not None

        row = result.iloc[0]
        expected = (100.0 * 2.0 + 300.0 * 1.0) / (100.0 + 300.0)
        assert row["Weighted_CO2_intensity"] == pytest.approx(expected)
        assert row["capacity_used_kt_y"] == pytest.approx(400.0)
        assert row["n_plants"] == 2


class TestPartialNaNPairwiseSafe:
    def test_one_nan_co2_row_excluded_result_equals_single_valid_value(self, tmp_path):
        csv_file = _write_csv(
            tmp_path,
            [
                _row("steel-iq_baseline_2026", "EUR", "F1", 100.0, np.nan),
                _row("steel-iq_baseline_2026", "EUR", "F2", 300.0, 1.5),
            ],
        )
        result = compute_steel_iq_co2_intensity(csv_file, "ATLAS", "combined", verbose=False)
        assert result is not None

        row = result.iloc[0]
        assert row["Weighted_CO2_intensity"] == pytest.approx(1.5)
        assert row["capacity_used_kt_y"] == pytest.approx(300.0)
        assert row["n_plants"] == 1


class TestAllNaNGroupDropped:
    def test_group_with_no_usable_co2_data_is_dropped_not_returned_as_nan_row(self, tmp_path):
        csv_file = _write_csv(
            tmp_path,
            [
                _row("steel-iq_no_co2_data", "EUR", "F1", 100.0, np.nan),
                _row("steel-iq_no_co2_data", "EUR", "F2", 300.0, np.nan),
                _row("steel-iq_baseline_2026", "EUR", "F3", 100.0, 2.0),
            ],
        )
        result = compute_steel_iq_co2_intensity(csv_file, "ATLAS", "combined", verbose=False)
        assert result is not None

        assert "steel-iq_no_co2_data" not in result["mode"].values
        assert list(result["mode"]) == ["steel-iq_baseline_2026"]


class TestZeroCapacityExcluded:
    def test_zero_capacity_row_excluded_from_weighted_mean(self, tmp_path):
        csv_file = _write_csv(
            tmp_path,
            [
                _row("steel-iq_baseline_2026", "EUR", "F1", 0.0, 99.0),
                _row("steel-iq_baseline_2026", "EUR", "F2", 100.0, 2.0),
            ],
        )
        result = compute_steel_iq_co2_intensity(csv_file, "ATLAS", "combined", verbose=False)
        assert result is not None

        row = result.iloc[0]
        assert row["Weighted_CO2_intensity"] == pytest.approx(2.0)
        assert row["n_plants"] == 1


class TestDuplicateFurnaceGroupFailsLoudly:
    def test_duplicate_furnace_group_within_mode_region_returns_none_not_wrong_number(
        self, tmp_path, capsys
    ):
        csv_file = _write_csv(
            tmp_path,
            [
                _row("steel-iq_baseline_2026", "EUR", "F1", 100.0, 2.0),
                _row(
                    "steel-iq_baseline_2026", "EUR", "F1", 100.0, 2.0
                ),  # duplicate furnace_group_id
            ],
        )
        result = compute_steel_iq_co2_intensity(csv_file, "ATLAS", "combined", verbose=True)
        assert result is None

        captured = capsys.readouterr()
        assert "Duplicate furnace_group_id" in captured.out


class TestMultipleRegionsAndModesIndependent:
    def test_groups_computed_independently_per_mode_and_region(self, tmp_path):
        csv_file = _write_csv(
            tmp_path,
            [
                _row("steel-iq_baseline_2026", "EUR", "F1", 100.0, 2.0),
                _row("steel-iq_baseline_2026", "CHA", "F2", 100.0, 3.0),
                _row("steel-iq_coking_coal_and_coal_up10", "EUR", "F3", 100.0, 2.5),
            ],
        )
        result = compute_steel_iq_co2_intensity(csv_file, "ATLAS", "combined", verbose=False)
        assert result is not None
        assert len(result) == 3

        eur_baseline = result[
            (result["mode"] == "steel-iq_baseline_2026") & (result[REGION_COL] == "EUR")
        ].iloc[0]
        eur_coking = result[
            (result["mode"] == "steel-iq_coking_coal_and_coal_up10") & (result[REGION_COL] == "EUR")
        ].iloc[0]
        assert eur_baseline["Weighted_CO2_intensity"] == pytest.approx(2.0)
        assert eur_coking["Weighted_CO2_intensity"] == pytest.approx(2.5)
