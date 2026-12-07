import pandas as pd
import pytest

from src.pre_processing import A_12a_mic3_steel_costs as A12a

YEARS = [2025, 2030]


def _iamc(rows):
    """rows: (scenario, region, variable, unit, v2025, v2030) -> IAMC wide frame."""
    return pd.DataFrame(
        [
            {
                "model": "FORECAST",
                "scenario": s,
                "region": r,
                "variable": v,
                "unit": u,
                2025: a,
                2030: b,
            }
            for s, r, v, u, a, b in rows
        ]
    )


@pytest.fixture
def mic3_dir(tmp_path, monkeypatch):
    cost = _iamc(
        [
            (1, "DE", "Raw steel|Production Cost", "EUR/t", 300.0, 290.0),
            (1, "DE", "Secondary steel|Production Cost", "EUR/t", 200.0, 180.0),
            (1, "BG", "Secondary steel|Production Cost", "EUR/t", 100.0, 100.0),
            (2, "DE", "Raw steel|Production Cost", "EUR/t", 400.0, 450.0),
            (2, "DE", "Secondary steel|Production Cost", "EUR/t", 250.0, 240.0),
            (2, "BG", "Secondary steel|Production Cost", "EUR/t", 120.0, 120.0),
        ]
    )
    prod = _iamc(
        [
            (1, "DE", "BF-BOF|Production", "Mt/year", 10.0, 10.0),
            (1, "DE", "Secondary EAF|Production", "Mt/year", 10.0, 10.0),
            (1, "BG", "Secondary EAF|Production", "Mt/year", 5.0, 5.0),
            # policy: BF-BOF replaced by BF-BOF-CCS in 2030; empty cells mean "route not used"
            (2, "DE", "BF-BOF|Production", "Mt/year", 10.0, None),
            (2, "DE", "BF-BOF-CCS|Production", "Mt/year", None, 10.0),
            (2, "DE", "Secondary EAF|Production", "Mt/year", 10.0, 10.0),
            (2, "BG", "Secondary EAF|Production", "Mt/year", 5.0, 5.0),
        ]
    )
    cost.to_excel(tmp_path / A12a.COST_FILE, index=False)
    prod.to_excel(tmp_path / A12a.PRODUCTION_FILE, index=False)
    region_map = tmp_path / "region_map.csv"
    pd.DataFrame({"iso3": ["DEU", "BGR"], "RegionCode": ["EUR", "EUR"]}).to_csv(
        region_map, index=False
    )
    monkeypatch.setattr(A12a.P, "REGION_MAP_RAW", region_map)
    return tmp_path


LABELS = {"1": "baseline", "2": "policy"}


def test_region_weighted_means_and_ccs_routes(mic3_dir):
    _, country, region = A12a.build_tables(mic3_dir, LABELS)
    reg = region.set_index(["scenario_label", "year"])
    # baseline 2025: raw 10 Mt @300; secondary 10 Mt @200 + 5 Mt @100
    assert reg.loc[("baseline", 2025), "cost_secondary_eur_per_t"] == pytest.approx(
        (2000 + 500) / 15
    )
    assert reg.loc[("baseline", 2025), "cost_total_eur_per_t"] == pytest.approx(
        (3000 + 2000 + 500) / 25
    )
    # CCS route counts as raw steel; NaN production is zero, not dropped
    assert reg.loc[("policy", 2030), "production_raw_Mt"] == pytest.approx(10.0)
    assert reg.loc[("policy", 2030), "cost_raw_eur_per_t"] == pytest.approx(450.0)
    bgr = country[(country["iso3"] == "BGR") & (country["year"] == 2025)]
    assert bgr["production_raw_Mt"].eq(0).all() and bgr["cost_raw_eur_per_t"].isna().all()


def test_production_without_cost_raises(mic3_dir):
    prod = pd.read_excel(mic3_dir / A12a.PRODUCTION_FILE)
    extra = prod.iloc[[0]].assign(region="BG")  # BG raw production, but no BG raw cost
    pd.concat([prod, extra]).to_excel(mic3_dir / A12a.PRODUCTION_FILE, index=False)
    with pytest.raises(ValueError, match="Production without cost"):
        A12a.build_tables(mic3_dir, LABELS)


CFG = {
    "anchor_year": 2025,
    "baseline_label": "baseline",
    "regions": ["EUR"],
    "route_group_cost": {"combined": "total", "fossil_unabated": "raw", "scrap_eaf": "secondary"},
    "tracks": {
        "mic3_baseline": {"scenario": "baseline", "trend": True},
        "mic3_policy": {"scenario": "policy", "trend": True},
        "mic3_policy_notrend": {"scenario": "policy", "trend": False},
    },
}


def test_track_deltas_anchor_and_trend(mic3_dir):
    _, _, region = A12a.build_tables(mic3_dir, LABELS)
    d = A12a.build_track_deltas(region, CFG, ["baseline", "2030"]).set_index(
        ["track", "route_group", "fit_year"]
    )["delta_eur_per_t"]
    for rg in ("combined", "fossil_unabated", "scrap_eaf"):
        assert d[("mic3_baseline", rg, "baseline")] == 0.0
    # baseline trend: raw 300 -> 290; secondary (10 Mt @200 + 5 Mt @100) -> (10 @180 + 5 @100)
    assert d[("mic3_baseline", "fossil_unabated", "2030")] == pytest.approx(-10.0)
    assert d[("mic3_baseline", "scrap_eaf", "2030")] == pytest.approx(2300 / 15 - 2500 / 15)
    # combined uses the production-weighted total: (3000+2500)/25 -> (2900+2300)/25
    assert d[("mic3_baseline", "combined", "2030")] == pytest.approx(5200 / 25 - 5500 / 25)
    # with trend: policy(2030) - baseline(2025); without: policy(2030) - baseline(2030)
    assert d[("mic3_policy", "fossil_unabated", "2030")] == pytest.approx(450.0 - 300.0)
    assert d[("mic3_policy_notrend", "fossil_unabated", "2030")] == pytest.approx(450.0 - 290.0)
    # at the anchor both policy variants coincide
    assert (
        d[("mic3_policy", "combined", "baseline")]
        == d[("mic3_policy_notrend", "combined", "baseline")]
    )


def test_track_deltas_missing_year_raises(mic3_dir):
    _, _, region = A12a.build_tables(mic3_dir, LABELS)
    with pytest.raises(KeyError, match="MIC3 data missing"):
        A12a.build_track_deltas(region, CFG, ["baseline", "2035"])
