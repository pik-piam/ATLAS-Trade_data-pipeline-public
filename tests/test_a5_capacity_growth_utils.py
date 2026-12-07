import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5_capacity_growth_utils import (
    growth_tables,
    levels_to_wide,
    rolling_growth,
    yearly_growth,
)


class TestGrowthUtils:
    def test_yearly_growth_null_for_zero_base(self):
        wide = pd.DataFrame([[0.0, 1.0, 2.0]], index=["X"], columns=[2000, 2001, 2002])
        growth = yearly_growth(wide)
        assert growth["cagr"].isna().tolist() == [True, False]
        assert growth["cagr"].iloc[1] == pytest.approx(1.0)

    def test_rolling_window_labels_and_base_year(self):
        wide = pd.DataFrame(
            [np.linspace(100, 200, 36)], index=["X"], columns=list(range(1990, 2026))
        )
        roll = rolling_growth(wide)
        assert roll["label"].iloc[0] == "91-95" and roll["label"].iloc[-1] == "21-25"
        assert len(roll) == 31
        first = roll.iloc[0]
        assert first["base_year"] == 1990 and first["last_year"] == 1995
        expected = (wide.loc["X", 1995] / wide.loc["X", 1990]) ** 0.2 - 1
        assert first["cagr_compound"] == pytest.approx(expected)

    def test_rolling_average_is_mean_of_yearly_rates(self):
        wide = pd.DataFrame(
            [[100.0, 110.0, 110.0, 121.0, 121.0, 133.1]], index=["X"], columns=range(2000, 2006)
        )
        roll = rolling_growth(wide).iloc[0]
        assert roll["avg_yearly_growth"] == pytest.approx((0.1 + 0 + 0.1 + 0 + 0.1) / 5)
        assert roll["cagr_compound"] == pytest.approx(1.331**0.2 - 1)

    def test_rolling_window_is_null_if_any_base_is_zero(self):
        wide = pd.DataFrame(
            [[100.0, 0.0, 10.0, 20.0, 30.0, 40.0]], index=["X"], columns=range(2000, 2006)
        )
        assert rolling_growth(wide)["avg_yearly_growth"].isna().all()

    def test_growth_tables_cover_every_technology(self):
        levels = pd.DataFrame(
            {
                "region": ["A"] * 12,
                "technology": ["BOF"] * 6 + ["EAF_IF"] * 6,
                "Year": list(range(2000, 2006)) * 2,
                "capacity_mt": [10.0] * 6 + [5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
            }
        )
        yearly, rolling = growth_tables(levels)
        assert set(yearly["technology"]) == {"BOF", "EAF_IF"}
        assert set(rolling["technology"]) == {"BOF", "EAF_IF"}
        assert levels_to_wide(levels, "BOF").loc["A"].nunique() == 1
