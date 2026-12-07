import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5d_REMIND_income_capped_trajectory import (
    DEFAULT_SERIES_TO_TECHNOLOGY,
    FINAL_COLS,
    _cap_one_series,
    compute_income_capped_trajectory,
)

BANDS = ["Low income", "Lower-middle income", "Upper-middle income", "High income"]
SERIES = list(DEFAULT_SERIES_TO_TECHNOLOGY)  # non_dri_steel_demand_mt, BF_BOF, SCRAP_EAF
NON_DRI = "non_dri_steel_demand_mt"


def _bounds(lo, hi):
    return pd.DataFrame(
        [
            {
                "income_band": band,
                "n": 10,
                "min_cagr": lo,
                "max_cagr": hi,
                "effective_min_cagr": lo,
                "effective_max_cagr": hi,
                "bounds_source": band,
            }
            for band in BANDS
        ]
    ).set_index("income_band")


WIDE_BOUNDS = _bounds(-0.20, 0.20)
NARROW_BOUNDS = _bounds(-0.05, 0.10)

HIGH_INCOME_GDP_PC = {
    y: 20000.0 for y in [2025, 2030, 2035, 2040, 2045, 2050]
}  # constant -> always High income


class TestCapOneSeriesPerPeriodClipping:
    def test_within_bounds_never_clips(self):
        years = [2025, 2030, 2035]
        remind_levels = {2025: 100.0, 2030: 105.0, 2035: 110.0}
        capped, trace = _cap_one_series(years, remind_levels, HIGH_INCOME_GDP_PC, WIDE_BOUNDS, {})
        assert all(not t["was_clipped"] for t in trace)
        assert capped[2035] == pytest.approx(remind_levels[2035])

    def test_persistently_extreme_growth_stays_clipped_every_period(self):
        years = [2025, 2030, 2035]
        # REMIND grows ~14.9%/yr, well above cap_max=10%, in both periods
        remind_levels = {2025: 100.0, 2030: 200.0, 2035: 400.0}
        capped, trace = _cap_one_series(years, remind_levels, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {})

        assert trace[0]["was_clipped"]
        assert capped[2030] == pytest.approx(100.0 * 1.10**5)
        assert trace[1]["was_clipped"]
        # each period clips independently from the CAPPED base, not the raw one
        assert capped[2035] == pytest.approx(capped[2030] * 1.10**5)

    def test_reverting_trend_is_not_chased_regression_for_caz_style_case(self):
        """REMIND declines sharply (clipped), then its OWN trend reverts to growing. The capped
        series must track REMIND's period-2 rate from its own (already-higher) base -- it must NOT
        keep applying period 1's floor just because it hasn't 'caught up' to raw."""
        years = [2025, 2030, 2035]
        remind_levels = {2025: 100.0, 2030: 70.0, 2035: 75.0}  # p1: -6.7%/yr; p2: +1.37%/yr
        capped, trace = _cap_one_series(years, remind_levels, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {})

        assert trace[0]["was_clipped"]  # -6.7% < cap_min=-5% -> clipped to -5%
        assert capped[2030] == pytest.approx(100.0 * 0.95**5)

        remind_cagr_p2 = (75.0 / 70.0) ** (1 / 5) - 1
        assert not trace[1]["was_clipped"]
        assert capped[2035] == pytest.approx(capped[2030] * (1 + remind_cagr_p2) ** 5)
        assert capped[2035] > capped[2030]

    def test_dynamic_income_band_can_change_cap_mid_horizon(self):
        """Region starts Lower-middle income, crosses into Upper-middle at 2035 -- the cap in each
        period must reflect the band as of that period's start year."""
        years = [2025, 2030, 2035]
        remind_levels = {2025: 100.0, 2030: 130.0, 2035: 170.0}
        gdp_pc = {2025: 3000.0, 2030: 4000.0, 2035: 6000.0}
        bounds = pd.DataFrame(
            [
                {
                    "income_band": "Lower-middle income",
                    "effective_min_cagr": -0.10,
                    "effective_max_cagr": 0.05,
                },
                {
                    "income_band": "Upper-middle income",
                    "effective_min_cagr": -0.10,
                    "effective_max_cagr": 0.02,
                },
            ]
        ).set_index("income_band")
        capped, trace = _cap_one_series(years, remind_levels, gdp_pc, bounds, {})
        assert trace[0]["income_band"] == "Lower-middle income"
        assert trace[1]["income_band"] == "Lower-middle income"

        gdp_pc = {2025: 3000.0, 2030: 6000.0, 2035: 6000.0}
        capped, trace = _cap_one_series(years, remind_levels, gdp_pc, bounds, {})
        assert trace[1]["income_band"] == "Upper-middle income"
        assert trace[1]["cap_max"] == pytest.approx(0.02)

    def test_both_levels_zero_passes_raw_through(self):
        """Nothing to cap when REMIND and the capped path are both at zero."""
        years = [2025, 2030]
        capped, trace = _cap_one_series(
            years, {2025: 0.0, 2030: 0.0}, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {}
        )
        assert capped[2030] == 0.0
        assert not trace[0]["was_clipped"]
        assert np.isnan(trace[0]["remind_cagr"])

    def test_negative_raw_level_is_invalid_and_passes_through(self):
        capped, trace = _cap_one_series(
            [2025, 2030], {2025: 10.0, 2030: -1.0}, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {}
        )
        assert capped[2030] == -1.0 and np.isnan(trace[0]["effective_cagr"])

    def test_phase_out_to_zero_is_capped_at_the_decline_bound(self):
        """REMIND drops the route to 0 (CAGR -100%); the capped path may only fall by cap_min."""
        capped, trace = _cap_one_series(
            [2025, 2030], {2025: 100.0, 2030: 0.0}, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {}
        )
        assert trace[0]["remind_cagr"] == pytest.approx(-1.0)
        assert trace[0]["was_clipped"]
        assert capped[2030] == pytest.approx(100.0 * 0.95**5)

    def test_route_already_zero_in_remind_keeps_declining_at_the_bound(self):
        """REMIND is 0 in both periods; the capped path (still positive) keeps falling at cap_min
        instead of jumping to REMIND's zero."""
        years = [2025, 2030, 2035]
        capped, trace = _cap_one_series(
            years, {2025: 100.0, 2030: 0.0, 2035: 0.0}, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {}
        )
        assert capped[2030] == pytest.approx(100.0 * 0.95**5)
        assert capped[2035] == pytest.approx(capped[2030] * 0.95**5)
        assert trace[1]["remind_cagr"] == pytest.approx(-1.0) and trace[1]["was_clipped"]

    def test_restart_from_zero_while_capped_path_is_positive_grows_at_the_growth_bound(self):
        years = [2025, 2030, 2035]
        capped, trace = _cap_one_series(
            years, {2025: 100.0, 2030: 0.0, 2035: 50.0}, HIGH_INCOME_GDP_PC, NARROW_BOUNDS, {}
        )
        assert np.isinf(trace[1]["remind_cagr"])
        assert capped[2035] == pytest.approx(capped[2030] * 1.10**5)


def _row(scenario, year, region, non_dri, dri=0.0):
    """One A_5b-shaped row. non_dri = BF_BOF + BF_BOF_CCS + SCRAP_EAF (fixed 50/20/30 mix);
    dri = DRI_H2 + DRI_NG + DRI_NG_CCS (fixed 40/40/20 mix); Total = non_dri + dri."""
    bf_bof, bf_bof_ccs, scrap = non_dri * 0.5, non_dri * 0.2, non_dri * 0.3
    dri_h2, dri_ng, dri_ng_ccs = dri * 0.4, dri * 0.4, dri * 0.2
    total = non_dri + dri
    total_bf_bof = bf_bof + bf_bof_ccs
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
        "Total_DRI_Steel": dri,
        "Total_BF_BOF_Steel": total_bf_bof,
        "DRI_Share": dri / total if total else 0.0,
        "SCRAP_Share": scrap / total if total else 0.0,
        "BF_BOF_Share": total_bf_bof / total if total else 0.0,
        "DRI_plus_BF_BOF_Share": (dri + total_bf_bof) / total if total else 0.0,
        NON_DRI: non_dri,
    }


PROJ_YEARS = [2025, 2030, 2035, 2040, 2045, 2050]


def _bounds_file(tmp_path, combined=WIDE_BOUNDS, bof=WIDE_BOUNDS, eaf=WIDE_BOUNDS, extra=None):
    """A_5c-shaped bounds table: one block per technology, all flagged used_for_cap."""
    frames = []
    for technology, bounds in (("combined", combined), ("BOF", bof), ("EAF_IF", eaf)):
        frames.append(
            bounds.reset_index().assign(source="GEM", technology=technology, used_for_cap=True)
        )
    if extra is not None:
        frames.append(extra)
    path = tmp_path / "bounds.parquet"
    pd.concat(frames, ignore_index=True).to_parquet(path)
    return path


def _drivers(tmp_path, regions):
    gdp_file = tmp_path / "f_gdp.cs3r"
    gdp_lines = ["* comment\n", "dummy,dummy,SSP1,SSP2\n"]
    pop_lines = ["* comment\n"]
    for r in regions:
        for y in PROJ_YEARS:
            gdp_lines.append(f"{y},{r},20000000,20000000\n")  # -> gdp/cap = 20000 (High income)
            pop_lines.append(f"{y},{r},SSP2,1000000000\n")
    gdp_file.write_text("".join(gdp_lines))
    pop_file = tmp_path / "st_population.cs4r"
    pop_file.write_text("".join(pop_lines))
    return gdp_file, pop_file


def _run(tmp_path, rows, regions=("AAA",), trace=False, **bounds_kwargs):
    remind_file = tmp_path / "remind.parquet"
    pd.DataFrame(rows, columns=FINAL_COLS).to_parquet(remind_file)
    bounds_file = _bounds_file(tmp_path, **bounds_kwargs)
    gdp_file, pop_file = _drivers(tmp_path, regions)
    output_file = tmp_path / "out.parquet"
    trace_file = tmp_path / "trace.parquet" if trace else None
    result = compute_income_capped_trajectory(
        str(remind_file),
        str(bounds_file),
        str(gdp_file),
        str(pop_file),
        str(output_file),
        trace_output_file=None if trace_file is None else str(trace_file),
        verbose=False,
    )
    return result, remind_file, output_file, trace_file


def _mild_rows():
    non_dri = {
        2005: 80.0,
        2025: 100.0,
        2030: 105.0,
        2035: 110.0,
        2040: 115.0,
        2045: 120.0,
        2050: 125.0,
    }
    rows = [_row("PkBudg1000", y, "AAA", non_dri[y]) for y in non_dri]
    rows += [_row("PkBudg1000", y, "World", non_dri[y] * 3) for y in non_dri]
    return rows


TIGHT = _bounds(-0.001, 0.005)  # AAA grows ~0.9-1.0%/yr in _mild_rows -> clipped at 0.5%


def _sorted(df):
    return df.sort_values(["Year", "remind_region"]).reset_index(drop=True)


class TestComputeIncomeCappedTrajectoryEndToEnd:
    def test_within_bounds_output_equals_input(self, tmp_path):
        result, remind_file, output_file, _ = _run(tmp_path, _mild_rows())
        assert result is not None
        pd.testing.assert_frame_equal(
            _sorted(pd.read_parquet(output_file)), _sorted(pd.read_parquet(remind_file))
        )

    def test_world_and_off_horizon_years_pass_through_raw(self, tmp_path):
        _, remind_file, output_file, _ = _run(
            tmp_path, _mild_rows(), combined=TIGHT, bof=TIGHT, eaf=TIGHT
        )
        out, raw = pd.read_parquet(output_file), pd.read_parquet(remind_file)
        merged = out.merge(raw, on=["scenario", "Year", "remind_region"], suffixes=("_c", "_r"))

        world = merged[merged.remind_region == "World"]
        for series in SERIES:
            assert (world[f"{series}_c"] - world[f"{series}_r"]).abs().max() == 0.0
        y2005 = merged[(merged.remind_region == "AAA") & (merged.Year == 2005)].iloc[0]
        assert y2005[f"{NON_DRI}_c"] == y2005[f"{NON_DRI}_r"]
        y2030 = merged[(merged.remind_region == "AAA") & (merged.Year == 2030)].iloc[0]
        assert y2030[f"{NON_DRI}_c"] == pytest.approx(100.0 * 1.005**5)
        assert y2030["BF_BOF_c"] == pytest.approx(50.0 * 1.005**5)
        assert y2030["SCRAP_EAF_c"] == pytest.approx(30.0 * 1.005**5)

    def test_only_the_three_capped_series_change(self, tmp_path):
        """Total, BF_BOF_CCS, DRI leaves, Total_* aggregates and shares stay byte-identical to REMIND
        raw even where the series are clipped."""
        _, remind_file, output_file, _ = _run(
            tmp_path, _mild_rows(), combined=TIGHT, bof=TIGHT, eaf=TIGHT
        )
        out, raw = _sorted(pd.read_parquet(output_file)), _sorted(pd.read_parquet(remind_file))
        others = [c for c in FINAL_COLS if c not in SERIES]
        pd.testing.assert_frame_equal(out[others], raw[others])
        for series in SERIES:
            assert not np.allclose(out[series], raw[series], rtol=1e-9), series

    @pytest.mark.parametrize(
        "tight_kwarg, changed",
        [("combined", NON_DRI), ("bof", "BF_BOF"), ("eaf", "SCRAP_EAF")],
    )
    def test_each_series_is_capped_with_its_own_technology_bounds(
        self, tmp_path, tight_kwarg, changed
    ):
        _, remind_file, output_file, _ = _run(tmp_path, _mild_rows(), **{tight_kwarg: TIGHT})
        out, raw = _sorted(pd.read_parquet(output_file)), _sorted(pd.read_parquet(remind_file))
        for series in SERIES:
            differs = not np.allclose(out[series], raw[series], rtol=1e-9)
            assert differs == (series == changed), series

    def test_total_in_bounds_but_non_dri_out_of_bounds_clips_only_non_dri(self, tmp_path):
        """Key regression: DRI ramps up as non-DRI is displaced, so the Total is flat (in bounds)
        while non-DRI falls ~6.9%/yr (below the -5% floor) -> only non-DRI-type series are clipped,
        the Total and DRI never."""
        non_dri = {2025: 100.0, 2030: 70.0, 2035: 70.0, 2040: 70.0, 2045: 70.0, 2050: 70.0}
        dri = {2025: 0.0, 2030: 30.0, 2035: 30.0, 2040: 30.0, 2045: 30.0, 2050: 30.0}
        rows = [_row("PkBudg1000", y, "BBB", non_dri[y], dri[y]) for y in PROJ_YEARS]
        _, _, output_file, _ = _run(
            tmp_path,
            rows,
            regions=("BBB",),
            combined=NARROW_BOUNDS,
            bof=WIDE_BOUNDS,
            eaf=WIDE_BOUNDS,
        )
        out = pd.read_parquet(output_file).set_index("Year")

        assert out.loc[2030, "raw_steel_demand_mt"] == pytest.approx(
            100.0
        )  # Total untouched (0%/yr)
        assert out.loc[2030, NON_DRI] == pytest.approx(100.0 * 0.95**5)  # non-DRI clipped at -5%
        assert out.loc[2030, "BF_BOF"] == pytest.approx(35.0)  # wide BOF bounds: as REMIND
        assert out.loc[2030, "Total_DRI_Steel"] == pytest.approx(30.0)  # DRI never capped

    def test_bf_bof_phase_out_to_zero_is_kept_positive_by_the_bof_decline_bound(self, tmp_path):
        levels = {2025: 100.0, 2030: 60.0, 2035: 20.0, 2040: 0.0, 2045: 0.0, 2050: 0.0}
        rows = [_row("PkBudg1000", y, "BBB", v) for y, v in levels.items()]
        _, _, output_file, _ = _run(tmp_path, rows, regions=("BBB",), bof=_bounds(-0.10, 0.10))
        out = pd.read_parquet(output_file).set_index("Year")
        # BF_BOF = 50% of non-DRI: 50 -> 30 (-9.7%/yr, inside the -10% bound) -> then REMIND falls
        # faster than -10%/yr or is 0, so every later period declines at exactly -10%/yr
        assert (out["BF_BOF"] > 0).all()
        assert out.loc[2030, "BF_BOF"] == pytest.approx(30.0)
        assert out.loc[2050, "BF_BOF"] == pytest.approx(30.0 * 0.9**20)

    def test_used_for_cap_filters_out_other_sources(self, tmp_path):
        oecd_tight = pd.concat(
            [
                TIGHT.reset_index().assign(source="OECD", technology=t, used_for_cap=False)
                for t in ("combined", "BOF", "EAF_IF")
            ]
        )
        _, remind_file, output_file, _ = _run(tmp_path, _mild_rows(), extra=oecd_tight)
        pd.testing.assert_frame_equal(
            _sorted(pd.read_parquet(output_file)), _sorted(pd.read_parquet(remind_file))
        )

    def test_trace_has_one_row_per_series_and_period(self, tmp_path):
        _, _, _, trace_file = _run(tmp_path, _mild_rows(), combined=TIGHT, trace=True)
        trace = pd.read_parquet(trace_file)
        assert set(trace["series"]) == set(SERIES)
        assert set(trace[trace["series"] == "BF_BOF"]["technology"]) == {"BOF"}
        assert len(trace) == len(SERIES) * (len(PROJ_YEARS) - 1)
        assert trace[trace["series"] == NON_DRI]["was_clipped"].all()
        assert not trace[trace["series"] == "BF_BOF"]["was_clipped"].any()

    def test_output_columns_match_final_cols_schema(self, tmp_path):
        _, _, output_file, _ = _run(tmp_path, _mild_rows())
        assert list(pd.read_parquet(output_file).columns) == FINAL_COLS

    def test_missing_series_column_returns_none_instead_of_crashing(self, tmp_path):
        rows = [{k: v for k, v in r.items() if k != NON_DRI} for r in _mild_rows()]
        remind_file = tmp_path / "remind.parquet"
        pd.DataFrame(rows).to_parquet(remind_file)
        result = compute_income_capped_trajectory(
            str(remind_file),
            str(_bounds_file(tmp_path)),
            str(tmp_path / "missing_gdp.cs3r"),
            str(tmp_path / "missing_pop.cs4r"),
            str(tmp_path / "out.parquet"),
            verbose=False,
        )
        assert result is None

    def test_missing_technology_bounds_returns_none(self, tmp_path):
        remind_file = tmp_path / "remind.parquet"
        pd.DataFrame(_mild_rows(), columns=FINAL_COLS).to_parquet(remind_file)
        bounds = WIDE_BOUNDS.reset_index().assign(
            source="GEM", technology="combined", used_for_cap=True
        )
        bounds_file = tmp_path / "only_combined.parquet"
        bounds.to_parquet(bounds_file)
        gdp_file, pop_file = _drivers(tmp_path, ("AAA", "World"))
        result = compute_income_capped_trajectory(
            str(remind_file),
            str(bounds_file),
            str(gdp_file),
            str(pop_file),
            str(tmp_path / "out.parquet"),
            verbose=False,
        )
        assert result is None


def _scrap_file(tmp_path, values, region="AAA"):
    """A_6d-REMIND-shaped available-scrap table: Time, region, value_mt."""
    path = tmp_path / "available_scrap.parquet"
    pd.DataFrame(
        [{"Time": y, "region": region, "value_mt": v} for y, v in values.items()]
    ).to_parquet(path)
    return path


def _run_with_scrap(tmp_path, scrap_values, from_year=2030):
    remind_file = tmp_path / "remind.parquet"
    pd.DataFrame(_mild_rows(), columns=FINAL_COLS).to_parquet(remind_file)
    gdp_file, pop_file = _drivers(tmp_path, ("AAA",))
    output_file = tmp_path / "out.parquet"
    trace_file = tmp_path / "scrap_trace.parquet"
    result = compute_income_capped_trajectory(
        str(remind_file),
        str(_bounds_file(tmp_path)),
        str(gdp_file),
        str(pop_file),
        str(output_file),
        available_scrap_file=str(_scrap_file(tmp_path, scrap_values)),
        scrap_cap_trace_output_file=str(trace_file),
        scrap_cap_from_year=from_year,
        verbose=False,
    )
    return result, remind_file, output_file, trace_file


class TestScrapAvailabilityCap:
    """_mild_rows: SCRAP_EAF = 0.3 * non_dri -> 30.0 (2025), 31.5 (2030), ..., 37.5 (2050)."""

    SCRAP = {2025: 1.0, 2030: 31.0, 2035: 100.0, 2040: 20.0, 2045: 100.0, 2050: 36.0}

    def _aaa(self, output_file):
        out = pd.read_parquet(output_file)
        return out[out.remind_region == "AAA"].set_index("Year")

    def test_scrap_eaf_is_min_of_income_capped_and_available(self, tmp_path):
        result, _, output_file, _ = _run_with_scrap(tmp_path, self.SCRAP)
        assert result is not None
        aaa = self._aaa(output_file)
        assert aaa.loc[2030, "SCRAP_EAF"] == pytest.approx(31.0)  # 31.5 capped
        assert aaa.loc[2035, "SCRAP_EAF"] == pytest.approx(33.0)  # below cap, unchanged
        assert aaa.loc[2040, "SCRAP_EAF"] == pytest.approx(20.0)
        assert aaa.loc[2050, "SCRAP_EAF"] == pytest.approx(36.0)

    def test_years_before_from_year_world_and_other_columns_untouched(self, tmp_path):
        _, remind_file, output_file, _ = _run_with_scrap(tmp_path, self.SCRAP)
        out, raw = _sorted(pd.read_parquet(output_file)), _sorted(pd.read_parquet(remind_file))
        aaa = self._aaa(output_file)
        assert aaa.loc[2025, "SCRAP_EAF"] == pytest.approx(30.0)  # 2025 anchor: cap 1.0 ignored
        assert aaa.loc[2005, "SCRAP_EAF"] == pytest.approx(24.0)
        world = out[out.remind_region == "World"]
        assert (
            world["SCRAP_EAF"] - raw[raw.remind_region == "World"]["SCRAP_EAF"]
        ).abs().max() == 0.0
        others = [c for c in FINAL_COLS if c != "SCRAP_EAF"]
        pd.testing.assert_frame_equal(out[others], raw[others])

    def test_from_year_2025_also_caps_the_anchor(self, tmp_path):
        _, _, output_file, _ = _run_with_scrap(tmp_path, self.SCRAP, from_year=2025)
        assert self._aaa(output_file).loc[2025, "SCRAP_EAF"] == pytest.approx(1.0)

    def test_trace_flags_capped_rows(self, tmp_path):
        _, _, _, trace_file = _run_with_scrap(tmp_path, self.SCRAP)
        trace = pd.read_parquet(trace_file).set_index("Year")
        assert sorted(trace.index) == [2030, 2035, 2040, 2045, 2050]
        assert trace["was_capped"].to_dict() == {
            2030: True,
            2035: False,
            2040: True,
            2045: False,
            2050: True,
        }
        assert trace.loc[2030, "scrap_eaf_income_capped_mt"] == pytest.approx(31.5)

    def test_missing_region_year_in_scrap_file_fails(self, tmp_path):
        result, *_ = _run_with_scrap(tmp_path, {y: 100.0 for y in (2030, 2035, 2040)})
        assert result is None
