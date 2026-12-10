import numpy as np
import pandas as pd
import pytest

import src.pre_processing.A_11d_steel_iq_supply_curve_selection as A11D
from src.pre_processing.A_11_steel_iq_utils_curve_fitting import (
    CANDIDATE_MODELS,
    is_valid,
    select_best_fit,
)
from src.pre_processing.A_11d_steel_iq_supply_curve_selection import (
    REMIND_CONFIG,
    _log_price_rise,
    flat_ladder_params,
    flat_ladder_rate,
    process_steel_iq_supply_curve_selection,
)

SCENARIO = REMIND_CONFIG["default"][0]  # real configured default, e.g. "PkBudg1000"


@pytest.fixture(autouse=True)
def _remind_production_basis(monkeypatch):
    """These tests cover the REMIND-production targets (baseline rebasing, per-year targets), so
    pin quantity_basis to remind_production regardless of config.yaml's current default
    (steel_iq_capacity needs extra capacity inputs these tiny fixtures don't provide)."""
    monkeypatch.setattr(A11D, "QUANTITY_BASIS", "remind_production")


def _steel_iq_csv(tmp_path, region, mode, n=6, cost_start=100.0, cost_step=20.0, capacity=10.0):
    """A tiny multi-point Steel-iq price ladder for one (mode, region)."""
    rows = []
    for i in range(n):
        rows.append(
            {
                "mode": mode,
                "remind_region": region,
                "production_cost_eur_per_t": cost_start + i * cost_step,
                "capacity_kt_y": capacity * 1000,  # kt
                "year": 2025,
            }
        )
    path = tmp_path / "steel_iq.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _a5b_parquet(tmp_path, region, values_by_year, non_dri_by_year=None):
    """Minimal A_5b-shaped file: scenario, Year, remind_region, raw_steel_demand_mt (the Total)
    and non_dri_steel_demand_mt (Total minus DRI, what the `combined` route group targets).
    non_dri defaults to the Total (i.e. no DRI)."""
    non_dri_by_year = non_dri_by_year or {}
    rows = [
        {
            "scenario": SCENARIO,
            "Year": y,
            "remind_region": region,
            "raw_steel_demand_mt": v,
            "non_dri_steel_demand_mt": non_dri_by_year.get(y, v),
        }
        for y, v in values_by_year.items()
    ]
    path = tmp_path / "a5b.parquet"
    pd.DataFrame(rows).to_parquet(path, index=False)
    return path


class TestBaselineRebasing:
    def test_baseline_curve_max_supply_matches_remind_2025_not_raw_steeliq_capacity(self, tmp_path):
        # 6 points x 10 Mt capacity each = 60 Mt raw Steel-iq ladder; REMIND says 2025 production
        # is only 25 Mt for this region (a real capacity/production gap, e.g. like MEA/REF).
        steel_iq_csv = _steel_iq_csv(tmp_path, "AAA", "steel-iq_baseline_2026", n=6, capacity=10.0)
        a5b = _a5b_parquet(tmp_path, "AAA", {2025: 25.0, 2030: 30.0})

        fit_summary, selected = process_steel_iq_supply_curve_selection(
            steel_iq_input=steel_iq_csv,
            a5b_input=a5b,
            fit_summary_output=tmp_path / "fit_summary.parquet",
            selected_fit_output=tmp_path / "selected.parquet",
            region_type="REMIND",
            route_group="combined",
        )

        baseline_row = selected[
            (selected.remind_region == "AAA") & (selected.year == "baseline")
        ].iloc[0]
        assert baseline_row["max_supply_Mt"] == pytest.approx(25.0)  # REMIND's value, not 60 (raw)

    def test_projection_year_max_supply_still_equals_its_own_remind_target(self, tmp_path):
        """The 2030 curve's endpoint must equal REMIND's 2030 target regardless of the baseline
        rebase -- confirms the rebase doesn't leak into or change the projected years."""
        steel_iq_csv = _steel_iq_csv(tmp_path, "AAA", "steel-iq_baseline_2026", n=6, capacity=10.0)
        a5b = _a5b_parquet(tmp_path, "AAA", {2025: 25.0, 2030: 30.0})

        _, selected = process_steel_iq_supply_curve_selection(
            steel_iq_input=steel_iq_csv,
            a5b_input=a5b,
            fit_summary_output=tmp_path / "fit_summary.parquet",
            selected_fit_output=tmp_path / "selected.parquet",
            region_type="REMIND",
            route_group="combined",
        )
        proj_row = selected[(selected.remind_region == "AAA") & (selected.year == "2030")].iloc[0]
        assert proj_row["max_supply_Mt"] == pytest.approx(30.0)

    def test_combined_route_group_targets_non_dri_column_not_the_total(self, tmp_path):
        """`combined` = fossil_unabated + scrap_eaf Steel-iq plants (no DRI) -> its baseline and
        projected curves must follow REMIND's Total-minus-DRI series, not the Total."""
        steel_iq_csv = _steel_iq_csv(tmp_path, "AAA", "steel-iq_baseline_2026", n=6, capacity=10.0)
        # Total: 25 (2025, no DRI yet) / 60 (2030, of which 30 is DRI) -> non-DRI: 25 / 30
        a5b = _a5b_parquet(
            tmp_path,
            "AAA",
            {2025: 25.0, 2030: 60.0},
            non_dri_by_year={2025: 25.0, 2030: 30.0},
        )

        _, selected = process_steel_iq_supply_curve_selection(
            steel_iq_input=steel_iq_csv,
            a5b_input=a5b,
            fit_summary_output=tmp_path / "fit_summary.parquet",
            selected_fit_output=tmp_path / "selected.parquet",
            region_type="REMIND",
            route_group="combined",
        )
        base = selected[(selected.remind_region == "AAA") & (selected.year == "baseline")].iloc[0]
        proj = selected[(selected.remind_region == "AAA") & (selected.year == "2030")].iloc[0]
        assert base["max_supply_Mt"] == pytest.approx(25.0)
        assert proj["max_supply_Mt"] == pytest.approx(30.0)  # non-DRI, not the Total's 60

    def test_missing_2025_target_falls_back_to_unrebased_baseline(self, tmp_path):
        """No REMIND 2025 value for this region -> baseline stays at Steel-iq's raw ladder max
        (60 Mt here) rather than crashing or silently dropping the curve."""
        steel_iq_csv = _steel_iq_csv(tmp_path, "AAA", "steel-iq_baseline_2026", n=6, capacity=10.0)
        a5b = _a5b_parquet(tmp_path, "AAA", {2030: 30.0})  # no 2025 row at all

        _, selected = process_steel_iq_supply_curve_selection(
            steel_iq_input=steel_iq_csv,
            a5b_input=a5b,
            fit_summary_output=tmp_path / "fit_summary.parquet",
            selected_fit_output=tmp_path / "selected.parquet",
            region_type="REMIND",
            route_group="combined",
        )
        baseline_row = selected[
            (selected.remind_region == "AAA") & (selected.year == "baseline")
        ].iloc[0]
        assert baseline_row["max_supply_Mt"] == pytest.approx(60.0)


class TestStrictlyConvexSelection:
    """Only strictly convex, increasing exp/power fits are eligible; ols never is."""

    @pytest.mark.parametrize(
        "model, params, expected",
        [
            ("exp_free", {"a": 100.0, "b": 0.01}, True),
            ("exp_free", {"a": 90.0, "b": 0.01}, False),  # starts below the price floor
            ("exp_free", {"a": 100.0, "b": 0.0}, False),  # flat
            ("exp_anchored", {"y0": 100.0, "b": 0.02}, True),
            ("exp_anchored", {"y0": 100.0, "b": -0.02}, False),  # falling
            ("power_free", {"c": 100.0, "a": 0.5, "p": 2.0}, True),
            ("power_free", {"c": 100.0, "a": 0.5, "p": 1.0}, False),  # linear
            ("power_free", {"c": 100.0, "a": 0.5, "p": -1.0}, False),  # convex but falling
            ("power_free", {"c": 90.0, "a": 0.5, "p": 2.0}, False),  # starts below the floor
            ("power_anchored", {"y0": 100.0, "a": 0.5, "p": 1.5}, True),
            ("power_anchored", {"y0": 100.0, "a": 0.5, "p": 0.5}, False),  # concave
            ("power_anchored", {"y0": 100.0, "a": -0.5, "p": 0.5}, False),  # convex but falling
            ("exp_free", {"a": 100.0, "b": 1e-15}, False),  # flat up to optimizer noise
            ("power_anchored", {"y0": 100.0, "a": 1e-20, "p": 2.0}, False),  # flat up to noise
        ],
    )
    def test_is_valid_requires_strictly_convex_and_increasing(self, model, params, expected):
        assert is_valid(model, params, y0=100.0, x_max=50.0) is expected

    def test_tiny_power_coefficient_on_long_mt_axis_is_valid(self):
        """Regression: CHA-sized curve (~1,000 Mt), a ~ 1e-10 and p ~ 4 still rises ~100 EUR/t."""
        params = {"c": 380.5, "a": 1.38e-10, "p": 3.95}
        assert is_valid("power_free", params, y0=358.3, x_max=1018.9)

    def test_ols_is_not_a_candidate(self):
        assert not any(m.startswith("ols") for m in CANDIDATE_MODELS)

    def test_ols_never_selected_even_with_the_best_r2(self):
        fits = {
            "ols_free": {"r_squared": 1.0, "params": {"a": 100.0, "b": 1.0}},
            "ols_anchored": {"r_squared": 1.0, "params": {"y0": 100.0, "b": 1.0}},
            "exp_free": {"r_squared": 0.9, "params": {"a": 100.0, "b": 0.01}},
            "exp_anchored": {"r_squared": 0.8, "params": {"y0": 100.0, "b": 0.01}},
            "power_free": {"r_squared": np.nan, "params": {}},
            "power_anchored": {"r_squared": np.nan, "params": {}},
        }
        best, _ = select_best_fit(fits, y0=100.0, x_max=50.0)
        assert best == "exp_free"

    def test_no_convex_candidate_selects_nothing(self):
        flat = {"r_squared": 1.0}
        fits = {
            "exp_free": {**flat, "params": {"a": 100.0, "b": 0.0}},
            "exp_anchored": {**flat, "params": {"y0": 100.0, "b": 0.0}},
            "power_free": {"r_squared": np.nan, "params": {}},
            "power_anchored": {**flat, "params": {"y0": 100.0, "a": 0.0, "p": 1.0}},
        }
        best, trace = select_best_fit(fits, y0=100.0, x_max=50.0)
        assert best is None
        assert all(status != "pass" for _, status in trace)


class TestFlatLadderCurve:
    """Flat ladders get a synthetic exp curve: file-median steepness, mean price = ladder price."""

    @pytest.mark.parametrize("k", [0.05, 0.2, 0.5])
    def test_flat_ladder_params_keep_the_mean_price_and_steepness(self, k):
        price, x_max = 450.0, 3.0
        p = flat_ladder_params(price, x_max, k)
        assert p["b"] * x_max == pytest.approx(k)
        mean = (
            p["y0"] * np.expm1(p["b"] * x_max) / (p["b"] * x_max)
        )  # mean of y0*e^(bx) on [0, x_max]
        assert mean == pytest.approx(price)
        assert p["y0"] < price < p["y0"] * np.exp(k)

    def test_rate_is_median_log_rise_of_fitted_baseline_curves_only(self):
        rows = pd.DataFrame(
            [
                # exp: ln rise = b * x_max
                {
                    "fit_source": "fitted",
                    "scenario": "baseline_2026",
                    "year": "baseline",
                    "selected_fit_model": "exp_free",
                    "max_supply_Mt": 10.0,
                    "exp_rate": 0.01,
                },
                {
                    "fit_source": "fitted",
                    "scenario": "baseline_2026",
                    "year": "baseline",
                    "selected_fit_model": "exp_anchored",
                    "max_supply_Mt": 10.0,
                    "exp_rate": 0.03,
                },
                # power: ln((c + a x^p) / c) = ln(1.2)
                {
                    "fit_source": "fitted",
                    "scenario": "baseline_2026",
                    "year": "baseline",
                    "selected_fit_model": "power_free",
                    "max_supply_Mt": 10.0,
                    "anchor_cost_EUR_p_t": 100.0,
                    "power_a": 0.2,
                    "power_exponent_p": 2.0,
                },
                # ignored: other scenario, projection year, flat placeholder
                {
                    "fit_source": "fitted",
                    "scenario": "iron_ore_up10",
                    "year": "baseline",
                    "selected_fit_model": "exp_free",
                    "max_supply_Mt": 10.0,
                    "exp_rate": 5.0,
                },
                {
                    "fit_source": "fitted",
                    "scenario": "baseline_2026",
                    "year": "2030",
                    "selected_fit_model": "exp_free",
                    "max_supply_Mt": 10.0,
                    "exp_rate": 5.0,
                },
                {
                    "fit_source": "flat_ladder",
                    "scenario": "baseline_2026",
                    "year": "baseline",
                    "selected_fit_model": None,
                    "max_supply_Mt": 10.0,
                },
            ]
        )
        assert flat_ladder_rate(rows) == pytest.approx(np.log(1.2))  # median of 0.1, 0.182, 0.3

    def test_flat_ladder_gets_synthetic_exp_curve(self, tmp_path):
        # AAA: convex price ladder; FLT: every plant at the same price.
        costs = {"AAA": [100.0, 110.0, 130.0, 170.0], "FLT": [100.0, 100.0, 100.0, 100.0]}
        rows = [
            {
                "mode": "steel-iq_baseline_2026",
                "remind_region": region,
                "production_cost_eur_per_t": c,
                "capacity_kt_y": 10_000,
                "year": 2025,
            }
            for region, cs in costs.items()
            for c in cs
        ]
        steel_iq_csv = tmp_path / "steel_iq.csv"
        pd.DataFrame(rows).to_csv(steel_iq_csv, index=False)
        a5b = tmp_path / "a5b.parquet"
        pd.DataFrame(
            [
                {
                    "scenario": SCENARIO,
                    "Year": y,
                    "remind_region": r,
                    "raw_steel_demand_mt": 30.0,
                    "non_dri_steel_demand_mt": 30.0,
                }
                for r in ["AAA", "FLT"]
                for y in (2025, 2030)
            ]
        ).to_parquet(a5b, index=False)

        _, selected = process_steel_iq_supply_curve_selection(
            steel_iq_input=steel_iq_csv,
            a5b_input=a5b,
            fit_summary_output=tmp_path / "fit_summary.parquet",
            selected_fit_output=tmp_path / "selected.parquet",
            region_type="REMIND",
            route_group="combined",
        )
        assert not selected.selected_fit_model.str.startswith("ols").any()
        # FLT is covered in every year AAA is, as a synthetic exp curve.
        assert set(zip(selected.remind_region, selected.year)) == {
            (r, y) for r in ("AAA", "FLT") for y in ("baseline", "2030")
        }
        flt = selected[selected.remind_region == "FLT"]
        assert (flt.fit_source == "flat_ladder").all()
        assert (flt.selected_fit_model == "exp_anchored").all()
        assert flt.r_squared.isna().all()
        assert (selected.loc[selected.remind_region == "AAA", "fit_source"] == "fitted").all()

        aaa_base = selected[(selected.remind_region == "AAA") & (selected.year == "baseline")].iloc[
            0
        ]
        k = flat_ladder_rate(selected)
        assert k == pytest.approx(_log_price_rise(aaa_base))  # the only fitted baseline curve
        for _, row in flt.iterrows():
            kx = row.exp_rate * row.max_supply_Mt
            assert kx == pytest.approx(k)
            assert row.exp_scale * np.expm1(kx) / kx == pytest.approx(100.0)  # mean = ladder price


def test_merged_ladder_points_stretches_each_part_and_pools_by_price():
    fossil = pd.DataFrame(
        {"total_cost_eur_per_t": [400.0, 500.0], "steel_iq_cumulative_supply_Mt": [1.0, 2.0]}
    )
    scrap = pd.DataFrame(
        {"total_cost_eur_per_t": [450.0, 500.0], "steel_iq_cumulative_supply_Mt": [1.0, 4.0]}
    )
    # fossil stretched 2 -> 4 Mt (x2), scrap 4 -> 2 Mt (x0.5)
    x, y = A11D.merged_ladder_points([fossil, scrap], [4.0, 2.0])
    np.testing.assert_allclose(x, [0.0, 2.0, 2.5, 6.0])
    np.testing.assert_allclose(y, [400.0, 400.0, 450.0, 500.0])
