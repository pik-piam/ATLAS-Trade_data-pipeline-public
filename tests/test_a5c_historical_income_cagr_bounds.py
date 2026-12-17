import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5_capacity_growth_utils import growth_tables
from src.pre_processing.A_5c_historical_income_cagr_bounds import (
    build_income_cagr_bounds,
    compute_capacity_cagr_history,
    compute_income_cagr_bounds,
)

YEARS = list(range(1990, 2026))
# constant GDP per capita per region -> constant income band
GDP_PER_CAPITA = {"LMI": 3000.0, "UMI": 8000.0, "HIC": 20000.0}


def _levels(specs):
    """specs: (region, technology, growth_fn(year) -> yearly growth) -> long capacity levels."""
    rows = []
    for region, technology, growth in specs:
        level = 100.0
        for year in YEARS:
            if year > YEARS[0]:
                level *= 1.0 + growth(year)
            rows.append(
                {"region": region, "technology": technology, "Year": year, "capacity_mt": level}
            )
    return pd.DataFrame(rows)


def _rolling(specs):
    return growth_tables(_levels(specs))[1]


def _gdp_pc_annual():
    index = pd.MultiIndex.from_product([GDP_PER_CAPITA, YEARS], names=["Region", "Year"])
    return pd.Series(
        [GDP_PER_CAPITA[region] for region, _ in index], index=index, name="gdp_per_capita"
    )


def _flat(rate):
    return lambda year: rate


BASE_SPECS = [
    ("LMI", "combined", _flat(0.03)),
    ("UMI", "combined", _flat(0.05)),
    ("HIC", "combined", _flat(0.01)),
]


class TestHistory:
    def test_windows_carry_band_at_base_year_and_selected_cagr_column(self):
        history = compute_capacity_cagr_history({"GEM": _rolling(BASE_SPECS)}, _gdp_pc_annual())
        first = history[(history["remind_region"] == "LMI")].iloc[0]
        assert first["base_year"] == 1990 and first["last_year"] == 1995
        assert first["income_band"] == "Lower-middle income"
        assert first["cagr"] == pytest.approx(0.03)
        bands = history.groupby("remind_region")["income_band"].first().to_dict()
        assert bands == {
            "HIC": "High income",
            "LMI": "Lower-middle income",
            "UMI": "Upper-middle income",
        }

    def test_cagr_column_switch_uses_compounded_equivalent(self):
        specs = [("LMI", "combined", lambda y: 0.10 if y % 2 == 0 else 0.0)]
        rolling = _rolling(specs)
        avg = compute_capacity_cagr_history({"GEM": rolling}, _gdp_pc_annual())
        comp = compute_capacity_cagr_history(
            {"GEM": rolling}, _gdp_pc_annual(), cagr_column="cagr_compound"
        )
        assert (avg["cagr"] != comp["cagr"]).any()
        assert comp["cagr"].iloc[0] == pytest.approx(comp["cagr_compound"].iloc[0])

    def test_window_range_limits_history(self):
        history = compute_capacity_cagr_history(
            {"GEM": _rolling(BASE_SPECS)}, _gdp_pc_annual(), start_year=2000, end_year=2020
        )
        assert history["base_year"].min() == 2000
        assert history["last_year"].max() == 2020

    def test_positive_outliers_above_threshold_are_flagged_negative_never(self):
        def growth(year):
            return {1996: 0.50, 2000: -0.40}.get(year, 0.02)

        history = compute_capacity_cagr_history(
            {"GEM": _rolling([("LMI", "combined", growth)])},
            _gdp_pc_annual(),
            exclude_cagr_above=0.10,
        )
        flagged = history[history["excluded_outlier"]]
        assert len(flagged) > 0 and (flagged["cagr"] > 0.10).all()
        assert (history[history["cagr"] < 0]["excluded_outlier"] == False).all()  # noqa: E712

    def test_in_bounds_window_uses_min_window_end_year(self):
        history = compute_capacity_cagr_history(
            {"GEM": _rolling(BASE_SPECS)}, _gdp_pc_annual(), min_window_end_year=2010
        )
        assert history.loc[history["last_year"] < 2010, "in_bounds_window"].eq(False).all()
        assert history.loc[history["last_year"] >= 2010, "in_bounds_window"].eq(True).all()

    def test_region_without_gdp_data_gets_no_band(self):
        rolling = _rolling([("ZZZ", "combined", _flat(0.02))])
        history = compute_capacity_cagr_history({"GEM": rolling}, _gdp_pc_annual())
        assert history["income_band"].isna().all()


class TestBounds:
    def _history(self, specs=None, **kwargs):
        return compute_capacity_cagr_history(
            {"GEM": _rolling(specs or BASE_SPECS)}, _gdp_pc_annual(), **kwargs
        )

    def test_min_max_per_technology_and_band_with_low_income_fallback(self):
        bounds = compute_income_cagr_bounds(self._history()).set_index(
            ["technology", "income_band"]
        )
        lm = bounds.loc[("combined", "Lower-middle income")]
        assert (
            lm["n"] > 0
            and lm["min_cagr"] == pytest.approx(0.03)
            and lm["max_cagr"] == pytest.approx(0.03)
        )
        assert bounds.loc[("combined", "High income"), "max_cagr"] == pytest.approx(0.01)

        low = bounds.loc[("combined", "Low income")]
        assert low["n"] == 0 and np.isnan(low["min_cagr"])
        assert low["effective_min_cagr"] == pytest.approx(0.03)
        assert low["bounds_source"] == "Lower-middle income"

    def test_technologies_are_independent(self):
        specs = BASE_SPECS + [
            ("LMI", "BOF", _flat(0.06)),
            ("UMI", "BOF", _flat(0.02)),
            ("HIC", "BOF", _flat(-0.02)),
        ]
        bounds = compute_income_cagr_bounds(self._history(specs)).set_index(
            ["technology", "income_band"]
        )
        assert bounds.loc[("BOF", "Lower-middle income"), "max_cagr"] == pytest.approx(0.06)
        assert bounds.loc[("combined", "Lower-middle income"), "max_cagr"] == pytest.approx(0.03)
        assert bounds.loc[("BOF", "High income"), "min_cagr"] == pytest.approx(-0.02)

    def test_outliers_do_not_set_the_bounds(self):
        def growth(year):
            return 0.60 if year == 1996 else 0.02

        specs = [
            ("LMI", "combined", growth),
            ("UMI", "combined", _flat(0.04)),
            ("HIC", "combined", _flat(0.01)),
        ]
        bounds = compute_income_cagr_bounds(self._history(specs, exclude_cagr_above=0.20))
        lm = bounds[bounds["income_band"] == "Lower-middle income"].iloc[0]
        assert lm["max_cagr"] < 0.20

    def test_only_windows_ending_after_min_window_end_year_set_the_bounds(self):
        def growth(year):
            return 0.08 if year < 2010 else 0.01

        specs = [
            ("LMI", "combined", growth),
            ("UMI", "combined", _flat(0.04)),
            ("HIC", "combined", _flat(0.01)),
        ]
        everything = compute_income_cagr_bounds(self._history(specs))
        recent = compute_income_cagr_bounds(self._history(specs, min_window_end_year=2015))
        pick = lambda b: b[b["income_band"] == "Lower-middle income"].iloc[0]  # noqa: E731
        assert pick(everything)["max_cagr"] == pytest.approx(0.08)
        assert pick(recent)["max_cagr"] == pytest.approx(0.01)
        assert pick(recent)["n"] < pick(everything)["n"]

    def test_used_for_cap_flags_only_the_capacity_source(self):
        history = compute_capacity_cagr_history(
            {"GEM": _rolling(BASE_SPECS), "OECD": _rolling(BASE_SPECS)}, _gdp_pc_annual()
        )
        bounds = compute_income_cagr_bounds(history, capacity_source="GEM")
        assert bounds.groupby("source")["used_for_cap"].all().to_dict() == {
            "GEM": True,
            "OECD": False,
        }

    def test_empty_fallback_band_is_an_error(self):
        specs = [("UMI", "combined", _flat(0.04)), ("HIC", "combined", _flat(0.01))]
        with pytest.raises(ValueError, match="Fallback band"):
            compute_income_cagr_bounds(self._history(specs))


class TestTrimExtremes:
    def _history_with_values(self, values, band="Lower-middle income"):
        """History rows for one technology whose windows carry exactly `values` as cagr."""
        rows = [
            {
                "source": "GEM",
                "technology": "combined",
                "remind_region": "AAA",
                "first_year": 2001 + i,
                "last_year": 2005 + i,
                "base_year": 2000 + i,
                "cagr": value,
                "income_band": band,
                "excluded_outlier": False,
                "in_bounds_window": True,
            }
            for i, value in enumerate(values)
        ]
        return pd.DataFrame(rows)

    def test_trimming_drops_the_lowest_and_highest_windows_at_each_end(self):
        values = [-0.30, -0.10, 0.00, 0.01, 0.02, 0.03, 0.05, 0.40, 0.60]
        bounds = compute_income_cagr_bounds(self._history_with_values(values), trim_extremes=2)
        lm = bounds[bounds["income_band"] == "Lower-middle income"].iloc[0]
        assert lm["min_cagr"] == pytest.approx(0.00) and lm["max_cagr"] == pytest.approx(0.05)
        assert lm["untrimmed_min_cagr"] == pytest.approx(-0.30)
        assert lm["untrimmed_max_cagr"] == pytest.approx(0.60)
        assert lm["n"] == 9 and lm["n_trimmed_each_end"] == 2

    def test_zero_trim_equals_plain_min_max(self):
        values = [-0.30, 0.0, 0.05, 0.60]
        lm = (
            compute_income_cagr_bounds(self._history_with_values(values), trim_extremes=0)
            .query("income_band == 'Lower-middle income'")
            .iloc[0]
        )
        assert (lm["min_cagr"], lm["max_cagr"]) == (pytest.approx(-0.30), pytest.approx(0.60))

    def test_band_with_too_few_windows_takes_the_fallback_bounds(self):
        lm = self._history_with_values([-0.10, 0.0, 0.01, 0.02, 0.03, 0.04, 0.09])
        umi = self._history_with_values([0.01, 0.02, 0.03, 0.04], band="Upper-middle income")
        bounds = compute_income_cagr_bounds(pd.concat([lm, umi]), trim_extremes=2).set_index(
            "income_band"
        )
        assert bounds.loc["Upper-middle income", "n"] == 4  # 4 <= 2 x 2: not enough to trim
        assert bounds.loc["Upper-middle income", "bounds_source"] == "Lower-middle income"
        assert bounds.loc["Upper-middle income", "effective_min_cagr"] == pytest.approx(0.01)
        assert bounds.loc["Upper-middle income", "n_trimmed_each_end"] == 0

    def test_trimming_uses_only_windows_that_pass_the_other_filters(self):
        history = self._history_with_values([0.01, 0.02, 0.03, 0.04, 0.05, 0.90, 0.02])
        history.loc[history["cagr"] == 0.90, "excluded_outlier"] = True  # never enters the trim
        lm = (
            compute_income_cagr_bounds(history, trim_extremes=1)
            .query("income_band == 'Lower-middle income'")
            .iloc[0]
        )
        assert lm["n"] == 6 and lm["max_cagr"] == pytest.approx(0.04)

    def test_trimming_flows_through_the_config(self, tmp_path):
        gem_file = tmp_path / "gem.parquet"
        _rolling(BASE_SPECS).to_parquet(gem_file)
        gdp_file, pop_file = _write_drivers(tmp_path)
        bounds_file = tmp_path / "bounds.parquet"
        assert build_income_cagr_bounds(
            str(gem_file),
            str(gdp_file),
            str(pop_file),
            str(tmp_path / "history.parquet"),
            str(bounds_file),
            config_overrides={"historical": {"trim_extremes": 3, "start_year": 2000}},
            verbose=False,
        )
        bounds = pd.read_parquet(bounds_file)
        own = bounds[bounds["used_for_cap"] & (bounds["income_band"] != "Low income")]
        assert set(own["n_trimmed_each_end"]) == {
            3
        }  # Low income has no windows: fallback, nothing trimmed
        history = pd.read_parquet(tmp_path / "history.parquet")
        assert history["base_year"].min() == 2000 and history["first_year"].min() == 2001


def _write_drivers(tmp_path):
    gdp = ["* comment\n", "dummy,dummy,SSP1,SSP2\n"]
    pop = ["* comment\n"]
    for region, per_capita in GDP_PER_CAPITA.items():
        for year in range(1990, 2030, 5):
            gdp.append(
                f"{year},{region},{per_capita * 1000},{per_capita * 1000}\n"
            )  # mil, 1e9 people
            pop.append(f"{year},{region},SSP2,1000000000\n")
            pop.append(f"{year},{region},SSP1,1000000000\n")
    gdp_file, pop_file = tmp_path / "f_gdp.cs3r", tmp_path / "st_population.cs4r"
    gdp_file.write_text("".join(gdp))
    pop_file.write_text("".join(pop))
    return gdp_file, pop_file


def test_build_income_cagr_bounds_end_to_end(tmp_path):
    gem_file = tmp_path / "gem.parquet"
    _rolling(BASE_SPECS).to_parquet(gem_file)
    gdp_file, pop_file = _write_drivers(tmp_path)
    history_file, bounds_file = tmp_path / "history.parquet", tmp_path / "bounds.parquet"

    result = build_income_cagr_bounds(
        str(gem_file),
        str(gdp_file),
        str(pop_file),
        str(history_file),
        str(bounds_file),
        verbose=False,
    )
    assert result == str(bounds_file)
    history = pd.read_parquet(history_file)
    bounds = pd.read_parquet(bounds_file)
    assert set(history["source"]) == {"GEM"}
    assert set(history["income_band"].dropna()) == {
        "Lower-middle income",
        "Upper-middle income",
        "High income",
    }
    used = bounds[bounds["used_for_cap"]]
    assert set(used["source"]) == {"GEM"}
    assert len(used) == 4  # one row per income band for the single technology
    assert used.set_index("income_band").loc["Upper-middle income", "max_cagr"] == pytest.approx(
        0.05
    )


def test_extra_rolling_files_add_comparison_sources_not_used_for_cap(tmp_path):
    gem_file, oecd_file = tmp_path / "gem.parquet", tmp_path / "oecd.parquet"
    _rolling(BASE_SPECS).to_parquet(gem_file)
    _rolling(BASE_SPECS).to_parquet(oecd_file)
    gdp_file, pop_file = _write_drivers(tmp_path)
    history_file, bounds_file = tmp_path / "history.parquet", tmp_path / "bounds.parquet"

    assert build_income_cagr_bounds(
        str(gem_file),
        str(gdp_file),
        str(pop_file),
        str(history_file),
        str(bounds_file),
        verbose=False,
        extra_rolling_files={"OECD": str(oecd_file)},
    )
    assert set(pd.read_parquet(history_file)["source"]) == {"GEM", "OECD"}
    bounds = pd.read_parquet(bounds_file)
    assert bounds.groupby("source")["used_for_cap"].all().to_dict() == {"GEM": True, "OECD": False}


def test_build_income_cagr_bounds_returns_none_on_missing_input(tmp_path):
    assert (
        build_income_cagr_bounds(
            str(tmp_path / "nope.parquet"),
            str(tmp_path / "nope.cs3r"),
            str(tmp_path / "nope.cs4r"),
            str(tmp_path / "h.parquet"),
            str(tmp_path / "b.parquet"),
            verbose=False,
        )
        is None
    )
