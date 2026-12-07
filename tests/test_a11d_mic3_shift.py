import pandas as pd
import pytest

from src.pre_processing.A_11_steel_iq_utils_curve_fitting import _prepare_steel_iq_prices
from src.pre_processing.A_11d_steel_iq_supply_curve_selection import apply_mic3_shift

REGION_COL = "remind_region"
ISO3_TO_REGION = {"DEU": "EUR", "ITA": "EUR", "USA": "USA"}


@pytest.fixture
def plants():
    return pd.DataFrame(
        {
            "mode": "steel-iq_baseline_2026",
            REGION_COL: ["EUR", "EUR", "EUR", "USA"],
            "iso3": ["DEU", "ITA", "DEU", "USA"],
            "production_cost_eur_per_t": [400.0, 450.0, 500.0, 400.0],
            "capacity_kt_y": [1000.0, 2000.0, 3000.0, 1000.0],
            "year": 2026,
        }
    )


def _deltas(delta):
    return pd.DataFrame({"remind_region": ["EUR"], "delta_eur_per_t": [delta]})


def test_shift_applies_to_every_plant_of_the_region_only(plants):
    out = apply_mic3_shift(plants, _deltas(100.0), ISO3_TO_REGION)
    assert out["production_cost_eur_per_t"].tolist() == [500.0, 550.0, 600.0, 400.0]
    assert plants["production_cost_eur_per_t"].tolist() == [
        400.0,
        450.0,
        500.0,
        400.0,
    ]  # input unchanged


def test_uniform_shift_keeps_ladder_order_and_supply(plants):
    base = _prepare_steel_iq_prices(plants, REGION_COL)
    shifted = _prepare_steel_iq_prices(
        apply_mic3_shift(plants, _deltas(100.0), ISO3_TO_REGION), REGION_COL
    )
    cols = ["capacity_kt_y", "steel_iq_cumulative_supply_Mt"]
    pd.testing.assert_frame_equal(shifted[cols], base[cols])
    eur = (base[REGION_COL] == "EUR").to_numpy()
    diff = shifted["total_cost_eur_per_t"] - base["total_cost_eur_per_t"]
    assert diff[eur].tolist() == [100.0] * eur.sum()
    assert diff[~eur].tolist() == [0.0] * (~eur).sum()


def test_zero_delta_gives_identical_ladder(plants):
    out = apply_mic3_shift(plants, _deltas(0.0), ISO3_TO_REGION)
    pd.testing.assert_frame_equal(
        _prepare_steel_iq_prices(out, REGION_COL), _prepare_steel_iq_prices(plants, REGION_COL)
    )
