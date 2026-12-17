import itertools

import numpy as np
import pandas as pd
import pytest

from src import utils
from src.pre_processing import A_3h_export_mix_index as a3h

GRADES = {
    "iron": [[7201, 7201], [7203, 7203]],
    "stainless": [[7218, 7223]],
    "alloy": [[7224, 7229]],
}


def _flows(rows):
    """rows: (year, exp_iso3, imp_iso3, exp_reg, imp_reg, k, q, v, category)."""
    df = pd.DataFrame(
        rows,
        columns=["year", "exp_iso3", "imp_iso3", "exp_reg", "imp_reg", "k", "q", "v", "category"],
    )
    df["grade"] = a3h.grade_of_hs6(df["k"].to_numpy(), GRADES)
    return df


def test_grade_of_hs6():
    k = np.array([720110, 720310, 721310, 721911, 722530, 720851])
    assert list(a3h.grade_of_hs6(k, GRADES)) == [
        "iron",
        "iron",
        "carbon",
        "stainless",
        "alloy",
        "carbon",
    ]


def test_weighted_fixed_effects_recovers_exact_effects():
    rng = np.random.default_rng(0)
    g = np.array([0.0, 0.3, -0.2])  # exporter
    d = np.array([0.0, 0.5, 1.0, -0.4])  # product
    z = np.array([0.0, 0.1])  # importer
    cells = np.array(list(itertools.product(range(3), range(4), range(2))))
    y = 6.0 + g[cells[:, 0]] + d[cells[:, 1]] + z[cells[:, 2]]
    w = rng.uniform(1, 100, len(cells))
    effects, r2, _, converged = a3h.weighted_fixed_effects(
        [cells[:, 0], cells[:, 1], cells[:, 2]], y, w, tol=1e-12
    )
    assert converged
    assert r2 == pytest.approx(1.0, abs=1e-10)
    for est, true in zip(effects, (g, d, z)):
        # identified up to a constant per block
        np.testing.assert_allclose(est - est[0], true - true[0], atol=1e-8)


def test_shift_share_identity_and_pure_mix():
    # A ships only the cheap product, B only the expensive one, both at world prices:
    # all of the unit-value gap is mix, price index is 1.
    flows = _flows(
        [
            (2022, "AAA", "CCC", "A", "C", 721310, 100.0, 50.0, "rebar"),  # 500/t
            (2022, "BBB", "CCC", "B", "C", 721911, 100.0, 150.0, "hotrolledcoil"),  # 1500/t
        ]
    )
    ss = a3h.shift_share(flows, "k").loc[2022]
    np.testing.assert_allclose(ss["uv_idx"], ss["mix_idx"] * ss["price_idx"])
    assert ss.loc["A", "uv_idx"] == pytest.approx(0.5)
    assert ss.loc["A", "mix_idx"] == pytest.approx(0.5)
    assert ss.loc["B", "price_idx"] == pytest.approx(1.0)


def test_shift_share_same_basket_is_pure_price():
    # Same basket, B charges 20% more on both products: mix 1, price ratio 1.2.
    flows = _flows(
        [
            (2022, "AAA", "CCC", "A", "C", 721310, 100.0, 50.0, "rebar"),
            (2022, "AAA", "CCC", "A", "C", 721911, 100.0, 100.0, "hotrolledcoil"),
            (2022, "BBB", "CCC", "B", "C", 721310, 100.0, 60.0, "rebar"),
            (2022, "BBB", "CCC", "B", "C", 721911, 100.0, 120.0, "hotrolledcoil"),
        ]
    )
    ss = a3h.shift_share(flows, "k").loc[2022]
    assert ss.loc["A", "mix_idx"] == pytest.approx(1.0)
    assert ss.loc["B", "mix_idx"] == pytest.approx(1.0)
    assert ss.loc["B", "price_idx"] / ss.loc["A", "price_idx"] == pytest.approx(1.2)


def test_shift_share_dest_pure_destination_mix():
    # Same product, market C pays 2x market D. A sells only into C, B only into D, each at
    # that market's price: A's price premium is all destination mix, net price index 1.
    flows = _flows(
        [
            (2022, "AAA", "CCC", "A", "C", 721310, 100.0, 100.0, "rebar"),  # 1000/t into C
            (2022, "BBB", "DDD", "B", "D", 721310, 100.0, 50.0, "rebar"),  # 500/t into D
        ]
    )
    ss = a3h.shift_share(flows, "k").loc[2022]
    sd = a3h.shift_share_dest(flows, "k").loc[2022]
    np.testing.assert_allclose(ss["price_idx"], sd["dest_idx"] * sd["price_net_idx"])
    assert ss.loc["A", "mix_idx"] == pytest.approx(1.0)
    assert sd.loc["A", "dest_idx"] / sd.loc["B", "dest_idx"] == pytest.approx(2.0)
    np.testing.assert_allclose(sd["price_net_idx"], 1.0)


def test_shift_share_dest_same_markets_is_pure_price():
    # Same product and markets, B charges 20% more in each: no destination effect.
    flows = _flows(
        [
            (2022, "AAA", "CCC", "A", "C", 721310, 100.0, 50.0, "rebar"),
            (2022, "AAA", "DDD", "A", "D", 721310, 100.0, 80.0, "rebar"),
            (2022, "BBB", "CCC", "B", "C", 721310, 100.0, 60.0, "rebar"),
            (2022, "BBB", "DDD", "B", "D", 721310, 100.0, 96.0, "rebar"),
        ]
    )
    sd = a3h.shift_share_dest(flows, "k").loc[2022]
    np.testing.assert_allclose(sd["dest_idx"], 1.0)
    assert sd.loc["B", "price_net_idx"] / sd.loc["A", "price_net_idx"] == pytest.approx(1.2)


def test_exporter_effects_normalised_and_aggregated():
    # Two exporter countries in region A (premium 1.0), one in region B (premium 1.5),
    # same products and destinations: B's effect / A's effect = 1.5, weighted mean ln = 0.
    rows = []
    for exp, reg, mult in [("AA1", "A", 1.0), ("AA2", "A", 1.0), ("BB1", "B", 1.5)]:
        for k, base in [(721310, 0.5), (721911, 1.0)]:
            for imp in ["CC1", "CC2"]:
                rows.append((2022, exp, imp, reg, "C", k, 100.0, 100.0 * base * mult, "x"))
    cells = _flows(rows)
    cells["uv"] = cells["v"] / cells["q"]
    fe, r2 = a3h.exporter_effects(cells, max_iter=5000, tol=1e-12)
    assert r2 == pytest.approx(1.0, abs=1e-8)
    assert fe["B"] / fe["A"] == pytest.approx(1.5)
    q = cells.groupby("exp_reg")["q"].sum()
    assert np.average(np.log(fe[q.index]), weights=q) == pytest.approx(0.0, abs=1e-12)


def test_compute_export_mix_index_columns_and_eur(monkeypatch):
    monkeypatch.setattr(
        utils,
        "add_eur_column",
        lambda df, year_col, value_col, output_col=None, fallback_rates=None: df.assign(
            **{output_col: df[value_col] * 0.9}
        ),
    )
    flows = _flows(
        [
            (2022, "AAA", "CCC", "A", "C", 721310, 100.0, 50.0, "rebar"),
            (2022, "AAA", "CCC", "A", "C", 721911, 100.0, 100.0, "hotrolledcoil"),
            (2022, "BBB", "CCC", "B", "C", 721310, 100.0, 60.0, "rebar"),
            (2022, "BBB", "CCC", "B", "C", 720110, 100.0, 40.0, "pigiron"),
        ]
    )
    config = {"export_mix_index": {"min_cell_tonnes": 10, "fe_max_iter": 2000, "fe_tol": 1e-10}}
    out = a3h.compute_export_mix_index(flows, config)
    assert list(out.columns) == a3h.OUTPUT_COLUMNS
    a = out.set_index("region").loc["A"]
    assert a["uv_eur_per_t"] == pytest.approx(150.0 * 0.9 * 1000 / 200.0)
    assert a["mix_adj_uv_eur_per_t"] == pytest.approx(a["uv_eur_per_t"] / a["mix_idx_hs6"])
    for level in ("hs6", "cat"):
        np.testing.assert_allclose(
            out[f"price_idx_{level}"], out[f"dest_idx_{level}"] * out[f"price_net_idx_{level}"]
        )
    np.testing.assert_allclose(
        out["uv_idx"], out["mix_idx_hs6"] * out["dest_idx_hs6"] * out["price_net_idx_hs6"]
    )
    b = out.set_index("region").loc["B"]
    assert b["share_iron"] == pytest.approx(0.5)
    assert b["share_carbon"] == pytest.approx(0.5)


def test_scope_and_category_map_from_real_config():
    config = utils.get_config()
    excluded = a3h.excluded_hs6_codes(config)
    assert 720211 in excluded  # ferro-alloys (NA_excl) are outside HS72_core
    assert 720410 in excluded  # scrap is outside HS72_core
    assert {720110, 720310} <= excluded  # pig iron and DRI are pre-products, outside HS72_core
    cat_map = a3h.hs6_category_map(config, config["export_mix_index"]["leaf_categories"])
    assert cat_map[721310] == "rebar"
    assert not excluded & set(cat_map)
