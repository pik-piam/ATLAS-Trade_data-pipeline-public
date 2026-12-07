import math

import pandas as pd
import pytest
import yaml

from src import utils

# ---------------------------------------------------------------------------
# SECTION 2: general utilities (pure functions)
# ---------------------------------------------------------------------------


class TestCleanString:
    def test_strips_and_collapses_whitespace(self):
        assert utils.clean_string("  Germany  ") == "Germany"

    def test_removes_non_breaking_space(self):
        assert utils.clean_string("United\xa0States") == "United States"

    def test_passes_through_nan(self):
        assert pd.isna(utils.clean_string(float("nan")))


class TestFilterYearColumns:
    def test_selects_and_sorts_numeric_columns(self):
        df = pd.DataFrame(columns=["iso3", "2020", "1998", "name", 2015])
        assert utils.filter_year_columns(df) == [1998, 2015, 2020]

    def test_applies_start_year_filter(self):
        df = pd.DataFrame(columns=["iso3", "2020", "1998", 2015])
        assert utils.filter_year_columns(df, start_year=2000) == [2015, 2020]

    def test_no_year_columns_returns_empty_list(self):
        df = pd.DataFrame(columns=["iso3", "RegionCode"])
        assert utils.filter_year_columns(df) == []


class TestMeltToLongFormat:
    def test_melts_wide_years_to_long(self):
        # Year columns must be int-labeled (as filter_year_columns() returns them) for the
        # int-cast in melt_to_long_format to actually trigger -- string-labeled year columns
        # (e.g. straight from a freshly-read CSV) stay as strings, since is_numeric_dtype() is
        # False for the melted var_name column in that case.
        df = pd.DataFrame({"iso3": ["DEU", "FRA"], 2020: [1.0, 2.0], 2021: [3.0, 4.0]})
        long_df = utils.melt_to_long_format(df, [2020, 2021], id_vars=["iso3"])
        assert set(long_df.columns) == {"iso3", "year", "value"}
        assert long_df["year"].tolist() == [2020, 2020, 2021, 2021]
        assert len(long_df) == 4


# ---------------------------------------------------------------------------
# SECTION 1: region mapping
# ---------------------------------------------------------------------------


class TestLoadAndCleanRegionMap:
    def test_reads_csv_zero_pads_unm49_and_keeps_additional_columns(
        self, tmp_path, patch_get_config
    ):
        csv_path = tmp_path / "region_map.csv"
        pd.DataFrame(
            {
                "unm49": [276, 250],
                "iso3": ["DEU", "FRA"],
                "RegionCode": ["EUR", "EUR"],
                "ATLAS_CODE": ["EUR_ATLAS", "EUR_ATLAS"],
                "name_1": ["Germany", "France"],
            }
        ).to_csv(csv_path, index=False)

        result = utils.load_and_clean_region_map(csv_path)

        assert result["unm49"].tolist() == ["276", "250"]
        assert "ATLAS_CODE" in result.columns
        assert "name_1" in result.columns

    def test_stacks_unm49_fallback_rows(self, tmp_path, patch_get_config):
        csv_path = tmp_path / "region_map.csv"
        pd.DataFrame(
            {
                "unm49": [276],
                "unm49_fallback": [999],
                "iso3": ["DEU"],
                "RegionCode": ["EUR"],
                "name_1": ["Germany"],
            }
        ).to_csv(csv_path, index=False)

        result = utils.load_and_clean_region_map(csv_path)

        # One real row + one stacked fallback row, both mapping to the same iso3/region.
        assert len(result) == 2
        assert set(result["unm49"]) == {"276", "999"}


class TestCreateRegionAliasMap:
    def test_melts_name_columns_into_country(self, region_df):
        alias_map = utils.create_region_alias_map(region_df)

        assert set(alias_map["country"]) == {
            "Germany",
            "Deutschland",
            "France",
            "United States",
            "USA",
        }
        assert "RegionCode" in alias_map.columns
        assert "ATLAS_CODE" in alias_map.columns
        # name_* columns must not survive as columns themselves.
        assert not any(c.startswith("name_") for c in alias_map.columns)


class TestCreateUnm49ToRegionDict:
    def test_builds_lookup_from_unm49(self, region_df):
        lookup = utils.create_unm49_to_region_dict(region_df)
        assert lookup["276"] == ("DEU", "EUR")
        assert lookup["840"] == ("USA", "USA")

    def test_includes_fallback_codes_without_overwriting(self):
        df = pd.DataFrame(
            {
                "unm49": ["276"],
                "unm49_fallback": [999.0],
                "iso3": ["DEU"],
                "RegionCode": ["EUR"],
            }
        )
        lookup = utils.create_unm49_to_region_dict(df)
        assert lookup["276"] == ("DEU", "EUR")
        assert lookup["999"] == ("DEU", "EUR")


class TestMapRegionsToTrade:
    def test_adds_regular_and_atlas_region_columns(self, region_df, patch_get_config):
        trade_df = pd.DataFrame({"i": ["276", "840"], "j": ["840", "276"], "v": [1, 2]})

        result = utils.map_regions_to_trade(trade_df, region_df)

        assert result.loc[0, "exp_iso3"] == "DEU"
        assert result.loc[0, "exp_region"] == "EUR"
        assert result.loc[0, "imp_iso3"] == "USA"
        assert result.loc[0, "exp_region_atlas"] == "EUR_ATLAS"

    def test_raises_on_missing_region_column(self, region_df, patch_get_config):
        trade_df = pd.DataFrame({"i": ["276"], "j": ["840"]})
        with pytest.raises(ValueError):
            utils.map_regions_to_trade(trade_df, region_df, region_col="NOT_A_COLUMN")


class TestIso3ToRegion:
    def test_maps_iso3_pairs_to_region_columns(self, region_df, patch_get_config):
        trade_df = pd.DataFrame({"i": ["deu", "usa"], "j": ["usa", "fra"]})

        result = utils.iso3_to_region(trade_df, region_df)

        assert result.loc[0, "exp_region"] == "EUR"
        assert result.loc[0, "imp_region"] == "USA"
        assert result.loc[1, "exp_region"] == "USA"


class TestReadMappingCsv:
    def test_reads_utf8_csv(self, tmp_path):
        csv_path = tmp_path / "mapping.csv"
        pd.DataFrame({"iso3": ["DEU"], "name": ["Germany"]}).to_csv(csv_path, index=False)

        result = utils.read_mapping_csv(csv_path)

        assert result.loc[0, "iso3"] == "DEU"

    def test_falls_back_across_encodings(self, tmp_path):
        csv_path = tmp_path / "mapping_latin1.csv"
        # "Côte d'Ivoire" encoded as latin-1/cp1252 is not valid utf-8, forcing the fallback path.
        content = "iso3,name\nCIV,C\xf4te d'Ivoire\n"
        csv_path.write_bytes(content.encode("cp1252"))

        result = utils.read_mapping_csv(csv_path)

        assert result.loc[0, "iso3"] == "CIV"


# ---------------------------------------------------------------------------
# SECTION 3: domain-specific processing
# ---------------------------------------------------------------------------


class TestCategorizeSteelProductsWs:
    def test_maps_hs6_and_hs2_codes_and_falls_back_for_unknown(self, patch_get_config):
        df = pd.DataFrame({"k": [721310, 72, 999999]})

        result = utils.categorize_steel_products_ws(df)

        categories_by_code = dict(zip(result["k"], result["category"]))
        assert categories_by_code[721310] == "rebar"
        assert categories_by_code[72] == "HS72"
        # 999999 isn't in any lookup -> chapter-specific fallback via _fallback_category_from_code.
        assert categories_by_code[999999] == "other_HS99"

    def test_explodes_multi_category_codes_into_one_row_each(
        self, patch_get_config, minimal_config
    ):
        # Make 721310 belong to both an individual and a composite category.
        minimal_config["hs_to_worldsteel_map"]["composite"] = {"crude_like": "P14_rebar"}
        df = pd.DataFrame({"k": [721310]})

        result = utils.categorize_steel_products_ws(df)

        assert set(result["category"]) == {"rebar", "crude_like"}
        assert len(result) == 2


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------


class TestGetUsedHs4CodesFromConfig:
    def test_extracts_unique_hs4_codes_from_hs6_products(self):
        config = {
            "hs_to_worldsteel_map": {"individual": {"rebar": "P14_rebar"}},
            "worldsteel_products": {"P14_rebar": [721310, 721420, 721399]},
        }
        assert utils.get_used_hs4_codes_from_config(config) == {7213, 7214}

    def test_missing_map_returns_empty_set(self):
        assert utils.get_used_hs4_codes_from_config({}) == set()


class TestHsKeepLists:
    def _config(self):
        return {
            "unctad": {
                "active_hs_code_lists": ["hs_codes_iron_steel", "hs_codes_primary_plastics"],
                "hs_codes_iron_steel": ["26", "7201", "72"],
                "hs_codes_primary_plastics": ["3901", "39", "4002", "40"],
                "hs_codes_cement_25": ["2501", "25"],  # defined but NOT active
                "transport_cost_param": "not an hs list",  # non hs_codes_ key ignored
            }
        }

    def test_active_hs4_codes_union_of_named_active_lists(self):
        assert utils.get_active_hs4_codes(self._config()) == {26, 7201, 72, 3901, 39, 4002, 40}

    def test_active_hs4_codes_excludes_inactive_lists(self):
        # cement (25/2501) is defined but not in active_hs_code_lists -> excluded
        assert 2501 not in utils.get_active_hs4_codes(self._config())
        assert 25 not in utils.get_active_hs4_codes(self._config())

    def test_active_hs4_codes_empty_or_missing_returns_empty_set(self):
        assert utils.get_active_hs4_codes({}) == set()
        assert utils.get_active_hs4_codes({"unctad": {}}) == set()

    def test_all_hs4_codes_union_of_every_hs_codes_list(self):
        # includes the inactive cement list; ignores the non-hs_codes_ key
        assert utils.get_all_hs4_codes(self._config()) == {
            26,
            7201,
            72,
            3901,
            39,
            4002,
            40,
            2501,
            25,
        }

    def test_all_hs2_codes_are_two_char_prefixes(self):
        assert utils.get_all_hs2_codes(self._config()) == {"26", "72", "39", "40", "25"}

    def test_all_hs_codes_empty_returns_empty_set(self):
        assert utils.get_all_hs4_codes({}) == set()
        assert utils.get_all_hs2_codes({}) == set()


class TestLoadConfig:
    def _write_minimal_config(self, tmp_path):
        config_path = tmp_path / "config.yaml"
        config_path.write_text(
            yaml.dump(
                {
                    "paths": {"base_dir": ".", "raw_data": "data/raw_data"},
                    "worldsteel_products": {"P14_rebar": [721310]},
                    "worldsteel_composites": {"P01_crude": ["P14_rebar"]},
                    "hs_to_worldsteel_map": {"individual": {}, "composite": {}},
                }
            )
        )
        return config_path

    def test_resolves_paths_relative_to_repo_root(self, tmp_path):
        config = utils.load_config(self._write_minimal_config(tmp_path))
        assert config["paths"]["base_dir"] == str(utils.repo_root)
        assert config["paths"]["raw_data"] == str(utils.repo_root / "data/raw_data")

    def test_expands_composite_products_from_references(self, tmp_path):
        config = utils.load_config(self._write_minimal_config(tmp_path))
        assert config["worldsteel_products"]["P01_crude"] == [721310]

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            utils.load_config(tmp_path / "does_not_exist.yaml")


# ---------------------------------------------------------------------------
# USD deflation helpers -- only the deterministic, no-lookup branches are covered here.
# Actual USD_<year> conversion factors come from the cet_units package's own data; asserting
# specific factors would make these tests brittle to a dependency we don't control.
# ---------------------------------------------------------------------------


class TestFindSupportedUsdYear:
    def test_returns_none_for_nan(self):
        assert utils._find_supported_usd_year(float("nan")) is None

    def test_returns_none_when_no_year_at_or_before_min_year_is_supported(self):
        # min_year defaults to 1800; requesting year 1 makes the search range empty.
        assert utils._find_supported_usd_year(1, min_year=1800) is None


class TestAddConstantUsdColumn:
    def test_fills_nan_column_when_target_year_unsupported(self):
        df = pd.DataFrame({"year": [2020, 2021], "value": [100.0, 200.0]})

        result = utils.add_constant_usd_column(df, "year", "value", target_year=1)

        assert math.isnan(result["value_CONST_1"].iloc[0])
        assert "deflator" not in result.columns


class TestFindSupportedCurrencyYear:
    def test_returns_none_for_nan(self):
        assert utils._find_supported_currency_year("USD", float("nan")) is None

    def test_returns_none_when_no_year_at_or_before_min_year_is_supported(self):
        assert utils._find_supported_currency_year("USD", 1, min_year=1800) is None

    def test_agrees_with_find_supported_usd_year(self):
        # The generic helper (used for both USD and EUR) should match the pre-existing
        # USD-only lookup for the same requested year.
        assert utils._find_supported_currency_year("USD", 2016) == utils._find_supported_usd_year(
            2016
        )


class TestAddEurColumn:
    def test_fills_nan_column_when_year_unsupported(self):
        df = pd.DataFrame({"year": [1, 2], "value": [100.0, 200.0]})

        result = utils.add_eur_column(df, "year", "value")

        assert math.isnan(result["value_EUR"].iloc[0])
        assert math.isnan(result["value_EUR"].iloc[1])
        assert "_usd_to_eur_factor" not in result.columns

    def test_uses_default_output_column_name(self):
        df = pd.DataFrame({"year": [1], "value": [100.0]})

        result = utils.add_eur_column(df, "year", "value")

        assert "value_EUR" in result.columns

    def test_respects_custom_output_column_name(self):
        df = pd.DataFrame({"year": [1], "value": [100.0]})

        result = utils.add_eur_column(df, "year", "value", output_col="custom_eur")

        assert "custom_eur" in result.columns
        assert "value_EUR" not in result.columns

    def test_converts_supported_year_to_a_finite_nonzero_value(self):
        # Deliberately not asserting a specific factor -- that comes from cet_units' own data
        # (see the module-level note above) -- just that a real, non-degenerate year converts.
        df = pd.DataFrame({"year": [2020], "value": [100.0]})

        result = utils.add_eur_column(df, "year", "value")

        assert math.isfinite(result["value_EUR"].iloc[0])
        assert result["value_EUR"].iloc[0] != 0
