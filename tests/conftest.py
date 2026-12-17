import pandas as pd
import pytest


@pytest.fixture
def region_df():
    """Minimal region-mapping dataframe matching load_and_clean_region_map()'s output shape."""
    return pd.DataFrame(
        {
            "unm49": ["276", "250", "840"],
            "iso3": ["DEU", "FRA", "USA"],
            "RegionCode": ["EUR", "EUR", "USA"],
            "ATLAS_CODE": ["EUR_ATLAS", "EUR_ATLAS", "USA_ATLAS"],
            "name_1": ["Germany", "France", "United States"],
            "name_2": ["Deutschland", "France", "USA"],
        }
    )


@pytest.fixture
def region_map_file(tmp_path):
    """Small Combined_REMIND_ATLAS-style region mapping CSV (one row per ISO3, name aliases)."""
    path = tmp_path / "region_map.csv"
    pd.DataFrame(
        {
            "iso3": ["CHN", "IND", "DEU", "FRA", "USA"],
            "RegionCode": ["CHA", "IND", "EUR", "EUR", "USA"],
            "ATLAS_CODE": ["CHN_A", "IND_A", "GER_A", "FRA_A", "USA_A"],
            "unm49": [156, 356, 276, 250, 840],
            "unm49_fallback": [None] * 5,
            "name_1": ["China", "India", "Germany", "France", "United States"],
            "name_2": [None, None, "Deutschland", None, "United States of America"],
        }
    ).to_csv(path, index=False)
    return path


@pytest.fixture
def minimal_config():
    """Minimal config dict covering only the keys utils.py functions actually read."""
    return {
        "additional_region_columns": {"ATLAS_CODE": "atlas"},
        "worldsteel_products": {
            "P14_rebar": [721310, 721420],
            "P28_ironore": [260111, 260112, 260120],
            "HS72": [72],
        },
        "hs_to_worldsteel_map": {
            "individual": {"rebar": "P14_rebar", "ironore": "P28_ironore", "HS72": "HS72"},
            "composite": {},
        },
    }


@pytest.fixture
def patch_get_config(monkeypatch, minimal_config):
    """Patch src.utils.get_config() to return minimal_config instead of loading config.yaml."""
    from src import utils

    monkeypatch.setattr(utils, "get_config", lambda: minimal_config)
    return minimal_config
