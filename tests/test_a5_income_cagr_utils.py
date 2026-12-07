import pandas as pd
import pytest

from src.pre_processing.A_5_income_cagr_utils import (
    DEFAULT_THRESHOLDS,
    INCOME_BAND_ORDER,
    classify_income_band,
    compute_gdp_per_capita,
    get_income_cap_config,
    interpolate_gdp_per_capita_annual,
    read_remind_gdp_total,
    read_remind_population,
)


def _write_gdp_file(tmp_path):
    """Minimal f_gdp.cs3r-shaped file: comment lines, then 'dummy,dummy,SSP1,SSP2' header,
    then Year,Region,val1,val2 rows (mil. constant 2017 Int$PPP)."""
    path = tmp_path / "f_gdp.cs3r"
    path.write_text(
        "* description: test\n"
        "* unit: mil. constant 2017 Int$PPP\n"
        "dummy,dummy,SSP1,SSP2\n"
        "2025,CHA,100000,105000\n"
        "2030,CHA,120000,126000\n"
    )
    return path


def _write_population_file(tmp_path):
    """Minimal st_population.cs4r-shaped file: comment lines, no header, Year,Region,Scenario,Value."""
    path = tmp_path / "st_population.cs4r"
    path.write_text(
        "* description: test\n"
        "* unit: inhabitants\n"
        "2025,CHA,SSP2,1400000000\n"
        "2030,CHA,SSP2,1390000000\n"
        "2025,CHA,SSP1,1400000000\n"
    )
    return path


class TestReaders:
    def test_read_remind_gdp_total_parses_comment_lines_and_melts_scenarios(self, tmp_path):
        gdp_file = _write_gdp_file(tmp_path)
        df = read_remind_gdp_total(str(gdp_file))
        assert set(df.columns) == {"Year", "Region", "ssp_scenario", "gdp_mn"}
        ssp2_2025 = df[(df.Year == 2025) & (df.Region == "CHA") & (df.ssp_scenario == "SSP2")]
        assert ssp2_2025["gdp_mn"].iloc[0] == pytest.approx(105000)

    def test_read_remind_population_parses_comment_lines_no_header(self, tmp_path):
        pop_file = _write_population_file(tmp_path)
        df = read_remind_population(str(pop_file))
        assert list(df.columns) == ["Year", "Region", "ssp_scenario", "population"]
        assert len(df) == 3


class TestGdpPerCapita:
    def test_unit_conversion_million_to_per_capita(self, tmp_path):
        gdp_df = read_remind_gdp_total(str(_write_gdp_file(tmp_path)))
        pop_df = read_remind_population(str(_write_population_file(tmp_path)))
        gdp_pc = compute_gdp_per_capita(gdp_df, pop_df, ssp_scenario="SSP2")

        expected_2025 = 105000 * 1e6 / 1400000000  # = 75000.0
        assert gdp_pc.loc[("CHA", 2025)] == pytest.approx(expected_2025)

    def test_filters_both_gdp_and_population_to_the_requested_ssp_scenario(self, tmp_path):
        gdp_df = read_remind_gdp_total(str(_write_gdp_file(tmp_path)))
        pop_df = read_remind_population(str(_write_population_file(tmp_path)))
        # SSP1 gdp_mn=100000 at 2025 (see _write_gdp_file), SSP1 population=1,400,000,000
        gdp_pc = compute_gdp_per_capita(gdp_df, pop_df, ssp_scenario="SSP1")
        assert gdp_pc.loc[("CHA", 2025)] == pytest.approx(100000 * 1e6 / 1400000000)
        # 2030 has no SSP1 population row -> that (Region, Year) is absent from the result
        assert ("CHA", 2030) not in gdp_pc.index


class TestInterpolateGdpPerCapitaAnnual:
    def _series(self):
        index = pd.MultiIndex.from_tuples(
            [("AAA", 2000), ("AAA", 2005), ("AAA", 2010), ("BBB", 2000), ("BBB", 2010)],
            names=["Region", "Year"],
        )
        return pd.Series([1000.0, 2000.0, 8000.0, 5000.0, 5000.0], index=index)

    def test_fills_every_year_between_grid_points_log_linearly(self):
        annual = interpolate_gdp_per_capita_annual(self._series())
        assert annual.loc[("AAA", 2000)] == pytest.approx(1000.0)
        assert annual.loc[("AAA", 2005)] == pytest.approx(2000.0)
        assert annual.loc[("AAA", 2002)] == pytest.approx(
            1000.0 * 2.0 ** (2 / 5)
        )  # constant growth
        assert annual.loc[("AAA", 2007)] == pytest.approx(2000.0 * 4.0 ** (2 / 5))

    def test_regions_with_a_shorter_grid_are_not_extrapolated(self):
        annual = interpolate_gdp_per_capita_annual(self._series())
        assert annual.loc[("BBB", 2003)] == pytest.approx(5000.0)
        assert ("BBB", 2011) not in annual.index
        assert annual.index.names == ["Region", "Year"]


class TestIncomeCapConfig:
    def test_defaults_come_from_config_and_overrides_merge_nested_dicts(self):
        cfg = get_income_cap_config(
            {"historical": {"min_window_end_year": 2010}, "capacity_source": "oecd"}
        )
        assert cfg["historical"]["min_window_end_year"] == 2010
        assert cfg["historical"]["window_years"] == 5  # untouched neighbour key survives the merge
        assert cfg["capacity_source"] == "oecd"
        assert cfg["series_to_technology"]["BF_BOF"] == "BOF"


class TestClassifyIncomeBand:
    @pytest.mark.parametrize(
        "value,expected",
        [
            (1000.0, "Low income"),
            (1175.0, "Low income"),  # closed lower bound
            (1175.01, "Lower-middle income"),
            (4635.0, "Lower-middle income"),
            (4635.01, "Upper-middle income"),
            (14375.0, "Upper-middle income"),
            (14375.01, "High income"),
            (100000.0, "High income"),
        ],
    )
    def test_threshold_boundaries(self, value, expected):
        result = classify_income_band(pd.Series([value]), DEFAULT_THRESHOLDS)
        assert result.iloc[0] == expected

    def test_band_order_constant_matches_thresholds_order(self):
        assert INCOME_BAND_ORDER == [
            "Low income",
            "Lower-middle income",
            "Upper-middle income",
            "High income",
        ]

    def test_vectorized_over_multiple_values(self):
        values = pd.Series([500.0, 2000.0, 8000.0, 20000.0])
        result = classify_income_band(values, DEFAULT_THRESHOLDS)
        assert list(result) == [
            "Low income",
            "Lower-middle income",
            "Upper-middle income",
            "High income",
        ]
