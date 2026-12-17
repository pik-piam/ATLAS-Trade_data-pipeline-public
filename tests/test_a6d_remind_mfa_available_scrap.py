import pandas as pd
import pytest

from src.pre_processing.A_6d_REMIND_MFA_available_scrap import process_available_scrap

COMPONENTS = [
    "steel_production_scrap_based",
    "excess_scrap",
    "eol_scrap_pre_trade",
    "eol_scrap_post_trade",
]


@pytest.fixture
def region_map(tmp_path):
    path = tmp_path / "region_map.csv"
    pd.DataFrame(
        {
            "unm49": ["276", "250", "156", "356"],
            "iso3": ["DEU", "FRA", "CHN", "IND"],
            "RegionCode": ["EUR", "EUR", "CHA", "IND"],
            "ATLAS_CODE": ["DEU", "FRA", "CHN", "IND"],
        }
    ).to_csv(path, index=False)
    return str(path)


def _write_inputs(tmp_path, regions):
    """One CSV per component; values in t, 'End Use' split for the pre-trade EOL flow."""
    files = {}
    for i, component in enumerate(COMPONENTS):
        rows = [
            {"Time": year, "Region": region, "value": (i + 1) * 1e6 * (j + 1)}
            for year in (2020, 2050)
            for j, region in enumerate(regions)
        ]
        df = pd.DataFrame(rows)
        if component == "eol_scrap_pre_trade":
            df = pd.concat(
                [
                    df.assign(**{"End Use": "Construction", "value": df["value"] / 2}),
                    df.assign(**{"End Use": "Transport", "value": df["value"] / 2}),
                ]
            )
        path = tmp_path / f"{component}.csv"
        df.to_csv(path, index=False)
        files[component] = str(path)
    return files


def test_h12_passes_regions_through(tmp_path, region_map):
    files = _write_inputs(tmp_path, ["EUR", "CHA", "IND"])
    out = tmp_path / "REMIND.parquet"
    result = process_available_scrap(
        files, region_map, None, {"REMIND": str(out)}, region_resolution="H12", verbose=False
    )
    assert result == str(out)
    df = pd.read_parquet(out)
    assert sorted(df["region"].unique()) == ["CHA", "EUR", "IND"]
    eur_2020 = df[(df["Time"] == 2020) & (df["region"] == "EUR")].iloc[0]
    assert eur_2020["value_mt"] == pytest.approx(1.0)
    assert eur_2020["excess_scrap_mt"] == pytest.approx(2.0)
    assert eur_2020["eol_scrap_pre_trade_mt"] == pytest.approx(3.0)
    assert eur_2020["eol_scrap_pre_trade_construction_mt"] == pytest.approx(1.5)


def test_iso3_aggregates_to_regions(tmp_path, region_map):
    files = _write_inputs(tmp_path, ["DEU", "FRA", "CHN", "IND"])
    outputs = {"REMIND": str(tmp_path / "REMIND.parquet"), "ATLAS": str(tmp_path / "ATLAS.parquet")}
    result = process_available_scrap(
        files, region_map, str(tmp_path / "iso3.parquet"), outputs, verbose=False
    )
    assert result is not None
    remind = pd.read_parquet(outputs["REMIND"])
    eur_2020 = remind[(remind["Time"] == 2020) & (remind["region"] == "EUR")].iloc[0]
    assert eur_2020["value_mt"] == pytest.approx(1.0 + 2.0)  # DEU + FRA
    assert pd.read_parquet(outputs["ATLAS"])["region"].nunique() == 4


def test_iso3_data_with_h12_fails(tmp_path, region_map):
    files = _write_inputs(tmp_path, ["DEU", "FRA", "CHN", "IND"])
    out = tmp_path / "REMIND.parquet"
    assert (
        process_available_scrap(
            files, region_map, None, {"REMIND": str(out)}, region_resolution="H12", verbose=False
        )
        is None
    )
    assert not out.exists()


def test_h12_data_with_iso3_fails(tmp_path, region_map):
    # IND is both a REMIND region and an ISO3 code, so the data is only partly unmapped
    files = _write_inputs(tmp_path, ["EUR", "CHA", "IND"])
    out = tmp_path / "REMIND.parquet"
    assert (
        process_available_scrap(
            files, region_map, str(tmp_path / "iso3.parquet"), {"REMIND": str(out)}, verbose=False
        )
        is None
    )
    assert not out.exists()


def test_h12_rejects_atlas_output(tmp_path, region_map):
    files = _write_inputs(tmp_path, ["EUR", "CHA", "IND"])
    outputs = {"REMIND": str(tmp_path / "REMIND.parquet"), "ATLAS": str(tmp_path / "ATLAS.parquet")}
    assert (
        process_available_scrap(
            files, region_map, None, outputs, region_resolution="H12", verbose=False
        )
        is None
    )
