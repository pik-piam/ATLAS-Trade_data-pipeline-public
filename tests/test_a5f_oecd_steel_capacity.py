import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5f_OECD_steel_capacity import (
    attach_regions,
    process_oecd_capacity_iso3,
    read_oecd_capacity,
)


def _oecd_csv(tmp_path, rows):
    """rows: (iso3, year, value, equipment, unit_mult)."""
    path = tmp_path / "oecd.csv"
    pd.DataFrame(
        [
            {
                "MEASURE": "CRUDE_STEEL_CAP",
                "EQUIPMENT": equipment,
                "REF_AREA": iso3,
                "TIME_PERIOD": year,
                "OBS_VALUE": value,
                "UNIT_MULT": mult,
            }
            for iso3, year, value, equipment, mult in rows
        ]
    ).to_csv(path, index=False)
    return path


class TestReadOecdCapacity:
    def test_keeps_total_equipment_and_converts_units_to_mt(self, tmp_path):
        path = _oecd_csv(
            tmp_path,
            [
                ("CHN", 2000, 100.0, "_T", 6),  # already millions of tonnes
                ("CHN", 2001, 90_000_000.0, "_T", 0),  # tonnes
                ("CHN", 2000, 999.0, "BOF", 6),  # other equipment: dropped
                ("IND", 2000, np.nan, "_T", 6),  # missing observation: dropped
            ],
        )
        out = read_oecd_capacity(path).set_index(["iso3", "Year"])["capacity_mt"]
        assert out.to_dict() == {("CHN", 2000): 100.0, ("CHN", 2001): 90.0}

    def test_missing_columns_raise(self, tmp_path):
        path = tmp_path / "bad.csv"
        pd.DataFrame({"REF_AREA": ["CHN"], "OBS_VALUE": [1.0]}).to_csv(path, index=False)
        with pytest.raises(ValueError, match="missing columns"):
            read_oecd_capacity(path)


class TestRegions:
    def test_attach_regions_adds_remind_and_atlas_codes(self, region_map_file):
        df = pd.DataFrame({"iso3": ["CHN", "DEU"], "Year": [2000, 2000], "capacity_mt": [1.0, 2.0]})
        out = attach_regions(df, region_map_file).set_index("iso3")
        assert out.loc["CHN", "RegionCode"] == "CHA"
        assert out.loc["DEU", "ATLAS_CODE"] == "GER_A"

    def test_unmatched_country_is_an_error(self, region_map_file):
        df = pd.DataFrame({"iso3": ["ZZZ"], "Year": [2000], "capacity_mt": [1.0]})
        with pytest.raises(ValueError, match="without a region mapping"):
            attach_regions(df, region_map_file)


def test_process_writes_iso3_table(tmp_path, region_map_file):
    oecd_file = _oecd_csv(tmp_path, [("DEU", 2000, 40.0, "_T", 6), ("CHN", 2000, 100.0, "_T", 6)])
    out_file = tmp_path / "iso3.parquet"
    assert process_oecd_capacity_iso3(str(oecd_file), str(region_map_file), str(out_file), False)
    out = pd.read_parquet(out_file)
    assert set(out["iso3"]) == {"DEU", "CHN"}
    assert set(out["technology"]) == {"combined"}
    assert {"RegionCode", "ATLAS_CODE"} <= set(out.columns)
