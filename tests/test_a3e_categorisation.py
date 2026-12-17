import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_3e_categorisation import categorise_by_year_hs, drop_rows_without_quantity


def test_drop_rows_without_quantity_drops_nan_and_zero_and_resets_index():
    df = pd.DataFrame(
        {"q": [10.0, np.nan, 0.0, 5.0], "v": [1.0, 2.0, 3.0, 4.0]}, index=[7, 8, 9, 10]
    )
    out = drop_rows_without_quantity(df)
    assert list(out["v"]) == [1.0, 4.0]
    assert list(out.index) == [0, 1]


def _flow(k, q, v):
    return {
        "year": 2022,
        "exp_iso3": "DEU",
        "imp_iso3": "USA",
        "k": k,
        "q": q,
        "v": v,
        "exp_region": "EUR",
        "imp_region": "USA",
        "exp_region_atlas": "EUR",
        "imp_region_atlas": "USA",
        "OECD_transport_ad-valorem": 0.05,
    }


def test_categorise_drops_quantityless_rows_and_pig_iron_from_core(tmp_path):
    rows = [
        _flow(721310, 100.0, 60.0),  # rebar
        _flow(721310, np.nan, 500.0),  # rebar value without quantity -> dropped everywhere
        _flow(720110, 50.0, 20.0),  # pig iron -> in HS72, not in HS72_core
    ]
    src = tmp_path / "in.parquet"
    out = tmp_path / "out.parquet"
    pd.DataFrame(rows).to_parquet(src, index=False)

    categorise_by_year_hs(src, out, 2022, 72)
    res = pd.read_parquet(out).set_index("category")

    assert res.loc["rebar", "q"] == pytest.approx(100.0)
    assert res.loc["rebar", "v"] == pytest.approx(60.0)
    assert res.loc["HS72", "v"] == pytest.approx(80.0)
    assert res.loc["HS72_core", "q"] == pytest.approx(100.0)
    assert res.loc["HS72_core", "v"] == pytest.approx(60.0)
