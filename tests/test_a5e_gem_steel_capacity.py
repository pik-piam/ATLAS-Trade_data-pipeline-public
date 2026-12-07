import numpy as np
import pandas as pd
import pytest

from src.pre_processing.A_5e_GEM_steel_capacity import (
    STEEL_UNIT_SHEETS,
    aggregate_gem_capacity_to_regional,
    build_iso3_stock,
    build_unit_table,
    country_stock,
    map_country_names,
    parse_capacity_ttpa,
    parse_year,
    process_gem_capacity_iso3,
    process_gem_units,
    regional_levels,
    removal_rule,
)

UNIT_HEADERS = [
    "GEM plant ID",
    "GEM unit ID",
    "Unit name",
    "Country/area",
    "Unit status",
    "Start date",
    "Pre-retirement announcement date",
    "Idled date",
    "Retired date",
    "Current capacity (ttpa)",
]
PLANT_DATA_HEADERS = [
    "GEM plant ID",
    "Country/area",
    "Start date",
    "Pre-retirement announcement date",
    "Idled date",
    "Retired date",
]
PLANT_CAPACITY_HEADERS = [
    "GEM plant ID",
    "Plant name (English)",
    "Country/area",
    "Status",
    "Start date",
    "Other/unspecified steel capacity (ttpa)",
]


def unit(technology, plant, uid, status, capacity, country="China", **dates):
    """One unit row; date keywords: start, pre, idle, retired (cells default to 'unknown')."""
    return {
        "technology": technology,
        "GEM plant ID": plant,
        "GEM unit ID": uid,
        "Unit name": f"{technology} {uid}",
        "Country/area": country,
        "Unit status": status,
        "Start date": dates.get("start", "unknown"),
        "Pre-retirement announcement date": dates.get("pre", "unknown"),
        "Idled date": dates.get("idle", "unknown"),
        "Retired date": dates.get("retired", "unknown"),
        "Current capacity (ttpa)": capacity,
    }


def write_workbooks(tmp_path, units, plant_data=(), plant_caps=()):
    """Steel-unit and plant-level workbooks in the layout of the GEM June 2026 downloads."""
    unit_path = tmp_path / "steel_units.xlsx"
    with pd.ExcelWriter(unit_path) as writer:
        for technology, sheet in STEEL_UNIT_SHEETS.items():
            rows = [u for u in units if u["technology"] == technology]
            frame = pd.DataFrame(rows, columns=["technology", *UNIT_HEADERS]).drop(
                columns="technology"
            )
            frame.to_excel(writer, sheet_name=sheet, index=False)
    plant_path = tmp_path / "plants.xlsx"
    with pd.ExcelWriter(plant_path) as writer:
        pd.DataFrame(list(plant_data), columns=PLANT_DATA_HEADERS).to_excel(
            writer, sheet_name="Plant data", index=False
        )
        pd.DataFrame(list(plant_caps), columns=PLANT_CAPACITY_HEADERS).to_excel(
            writer, sheet_name="Plant capacities and status", index=False
        )
    return unit_path, plant_path


def plant(pid, start="1980", country="China", pre="unknown", idle="unknown", retired="unknown"):
    return {
        "GEM plant ID": pid,
        "Country/area": country,
        "Start date": start,
        "Pre-retirement announcement date": pre,
        "Idled date": idle,
        "Retired date": retired,
    }


def plant_row(pid, status, other=np.nan, start="1980", country="China"):
    return {
        "GEM plant ID": pid,
        "Plant name (English)": f"Plant {pid}",
        "Country/area": country,
        "Status": status,
        "Start date": start,
        "Other/unspecified steel capacity (ttpa)": other,
    }


def build(tmp_path, units, plant_data=(), plant_caps=()):
    unit_path, plant_path = write_workbooks(tmp_path, units, plant_data, plant_caps)
    table, log = build_unit_table(unit_path, plant_path)
    return table.set_index("unit_id", drop=False), log


# ---------------------------------------------------------------- parsing
@pytest.mark.parametrize(
    "value, expected",
    [
        ("2023", 2023),
        ("2023-06-07", 2023),
        ("2015 - 2018", 2017),
        (2019, 2019),
        (pd.Timestamp("2021-05-04"), 2021),
        ("unknown", None),
        ("", None),
        (np.nan, None),
        (None, None),
    ],
)
def test_parse_year(value, expected):
    assert parse_year(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (700, 700.0),
        ("1,200", 1200.0),
        (">0", None),
        ("unknown", None),
        (np.nan, None),
        (None, None),
    ],
)
def test_parse_capacity(value, expected):
    assert parse_capacity_ttpa(value) == expected


def test_removal_rule_per_status():
    assert removal_rule("operating", 2012, 2005, 2003) == (2012, "retired", False, False)
    assert removal_rule("operating pre-retirement", None, 2005, 2003) == (
        None,
        "none",
        False,
        False,
    )
    assert removal_rule("mothballed", 2020, 2015, 2012) == (2012, "pre-retirement", False, False)
    assert removal_rule("mothballed pre-retirement", None, None, None) == (
        None,
        "undated",
        True,
        False,
    )
    assert removal_rule("retired", None, 2016, 2010) == (2016, "idled", False, False)
    assert removal_rule("retired", None, None, None) == (None, "undated", False, True)


# ---------------------------------------------------------------- unit table
def test_operating_units_leave_only_at_their_retired_year(tmp_path):
    table, _ = build(
        tmp_path,
        [
            unit("BOF", "P1", "U1", "operating", 1000, start="1990", pre="2005", idle="2010"),
            unit("BOF", "P1", "U2", "operating", 500, start="1990", retired="2030"),
            unit(
                "EAF",
                "P1",
                "U3",
                "operating pre-retirement",
                400,
                start="1990",
                retired="2012-03-01",
            ),
        ],
    )
    assert pd.isna(table.loc["U1", "removal_year"])  # pre-retirement / idled never remove
    assert table.loc["U2", "removal_year"] == 2030
    assert table.loc["U3", "removal_year"] == 2012


def test_mothballed_removed_at_earliest_date_and_undated_kept_and_flagged(tmp_path):
    table, log = build(
        tmp_path,
        [
            unit(
                "BOF",
                "P1",
                "U1",
                "mothballed",
                1000,
                start="1980",
                idle="2015",
                pre="2012",
                retired="2020",
            ),
            unit("EAF", "P1", "U2", "mothballed pre-retirement", 600, start="1980", idle="2018"),
            unit("EAF", "P1", "U3", "mothballed", 2000, start="1980"),
        ],
    )
    assert (table.loc["U1", "removal_year"], table.loc["U1", "removal_source"]) == (
        2012,
        "pre-retirement",
    )
    assert (table.loc["U2", "removal_year"], table.loc["U2", "removal_source"]) == (2018, "idled")
    assert bool(table.loc["U3", "mothballed_undated"]) and pd.isna(table.loc["U3", "removal_year"])
    assert log["reason"].str.startswith("mothballed, undated").sum() == 1


def test_retired_units_use_retired_date_then_proxy_and_undated_are_dropped(tmp_path):
    table, log = build(
        tmp_path,
        [
            unit("EAF", "P1", "U1", "retired", 500, start="1980", retired="2019"),
            unit("EAF", "P1", "U2", "retired", 300, start="1980", idle="2016"),
            unit("EAF", "P1", "U3", "retired", 200, start="1980"),
        ],
    )
    assert table["removal_year"].to_dict() == {"U1": 2019, "U2": 2016}
    assert log["reason"].str.startswith("dropped: retired without any date").sum() == 1
    assert log["reason"].str.startswith("retired without retired date").sum() == 1


def test_plant_level_closure_dates_are_the_fallback_for_units_without_their_own(tmp_path):
    table, log = build(
        tmp_path,
        [
            unit("BOF", "P1", "U1", "retired", 800, start="1960"),  # only the plant knows: 2021
            unit("BOF", "P1", "U2", "retired", 300, start="1960", retired="2019"),  # own date wins
            unit(
                "BOF", "P2", "U3", "mothballed pre-retirement", 350, start="1969"
            ),  # plant idled 2024
            unit("BOF", "P3", "U4", "operating", 500, start="1980"),  # plant dates never remove it
        ],
        plant_data=[
            plant("P1", retired="2021"),
            plant("P2", idle="2024"),
            plant("P3", idle="2010", pre="2005"),
        ],
    )
    assert (table.loc["U1", "removal_year"], table.loc["U1", "removal_date_level"]) == (
        2021,
        "plant",
    )
    assert (table.loc["U2", "removal_year"], table.loc["U2", "removal_date_level"]) == (
        2019,
        "unit",
    )
    assert (table.loc["U3", "removal_year"], table.loc["U3", "removal_source"]) == (2024, "idled")
    assert pd.isna(table.loc["U4", "removal_year"])
    assert not table["mothballed_undated"].any()
    assert log["reason"].tolist().count("plant-level closure date used") == 2
    assert not log["reason"].str.startswith("dropped").any()


def test_start_year_falls_back_to_plant_status_row_then_plant(tmp_path):
    table, log = build(
        tmp_path,
        [
            unit("BOF", "P1", "U1", "operating", 100, start="2001"),
            unit("BOF", "P1", "U2", "operating", 100),  # row start 1975
            unit("BOF", "P2", "U3", "operating", 100),  # only the plant start (1960)
            unit("BOF", "P3", "U4", "operating", 100),  # no start anywhere
        ],
        plant_data=[plant("P1"), plant("P2", start="1960"), plant("P3", start="unknown")],
        plant_caps=[plant_row("P1", "operating", start="1975")],
    )
    assert table["start_year"].to_dict() == {"U1": 2001, "U2": 1975, "U3": 1960}
    assert table["start_source"].to_dict() == {
        "U1": "unit",
        "U2": "plant_status_row",
        "U3": "plant",
    }
    assert log[log["reason"] == "dropped: no start year"]["unit_id"].tolist() == ["U4"]


def test_units_without_numeric_capacity_or_outside_statuses_are_excluded(tmp_path):
    table, log = build(
        tmp_path,
        [
            unit("EAF", "P1", "U1", "operating", 500, start="1990"),
            unit("EAF", "P1", "U2", "operating", ">0", start="1990"),
            unit("EAF", "P1", "U3", "announced", 500, start="2028"),
            unit("EAF", "P1", "U4", "construction", 500, start="2027"),
            unit("EAF", "P1", "U5", "cancelled", 500),
        ],
    )
    assert table.index.tolist() == ["U1"]
    assert log["reason"].tolist().count("dropped: no numeric capacity") == 1


def test_other_unspecified_capacity_not_covered_by_open_hearth_units_is_added(tmp_path):
    table, _ = build(
        tmp_path,
        [unit("OHF", "P9", "U1", "operating", 200, start="1970")],
        plant_data=[plant("P9", start="1970"), plant("P8", start="1985", retired="2015")],
        plant_caps=[
            plant_row("P9", "operating", other=600, start="1970"),  # 200 covered by the OHF unit
            plant_row("P8", "retired", other=300, start="1985"),  # no unit sheet entry at all
            plant_row("P7", "operating", other=0.0),
        ],
    )
    other = table[table["technology"] == "OTHER"].set_index("plant_id")
    assert other.loc["P9", "capacity_mt"] == pytest.approx(0.4)
    assert other.loc["P8", "capacity_mt"] == pytest.approx(0.3)
    assert other.loc["P8", "removal_year"] == 2015  # plant-level retired date
    assert "P7" not in other.index
    assert table.loc["U1", "technology"] == "OHF"


# ---------------------------------------------------------------- stock
def test_country_stock_year_end_convention_technologies_and_memo(tmp_path):
    table, _ = build(
        tmp_path,
        [
            unit("BOF", "P1", "U1", "retired", 1000, start="2000", retired="2010"),
            unit("EAF", "P1", "U2", "operating", 300, start="2005"),
            unit("IF", "P1", "U3", "operating", 200, start="2005"),
            unit("OHF", "P1", "U4", "operating", 100, start="2000"),
            unit("EAF", "P2", "U5", "mothballed", 400, start="2001", country="India"),
        ],
    )
    stock = country_stock(table.reset_index(drop=True), years=[1999, 2000, 2005, 2009, 2010, 2025])
    china = stock[stock["country"] == "China"].pivot(
        index="Year", columns="technology", values="capacity_mt"
    )
    assert china["BOF"].to_dict() == {
        1999: 0.0,
        2000: 1.0,
        2005: 1.0,
        2009: 1.0,
        2010: 0.0,
        2025: 0.0,
    }
    assert china["EAF_IF"][2005] == pytest.approx(0.5)  # EAF 300 + IF 200
    assert china["EAF_IF"][1999] == 0.0
    assert china["combined"][2005] == pytest.approx(
        1.6
    )  # + open hearth 100 ("other", combined only)
    assert china["combined"][2025] == pytest.approx(0.6)

    india = stock[stock["country"] == "India"].set_index(["technology", "Year"])
    assert india.loc[("EAF_IF", 2025), "of_which_mothballed_undated_mt"] == pytest.approx(0.4)
    assert india.loc[("BOF", 2025), "capacity_mt"] == 0.0


def test_removal_not_after_start_is_never_counted(tmp_path):
    table, log = build(
        tmp_path, [unit("EAF", "P1", "U1", "mothballed", 500, start="2003", idle="2001")]
    )
    stock = country_stock(table.reset_index(drop=True), years=[2000, 2003, 2010])
    assert stock["capacity_mt"].sum() == 0.0
    assert log["reason"].str.startswith("removal not after start").any()


# ---------------------------------------------------------------- regions
def test_map_country_names_uses_alias_map_and_rejects_unknown(region_map_file):
    mapping = map_country_names(
        ["China", "Deutschland", "United States of America"], region_map_file
    )
    by_country = mapping.set_index("country")
    assert by_country.loc["China", "RegionCode"] == "CHA"
    assert by_country.loc["Deutschland", "iso3"] == "DEU"
    assert by_country.loc["United States of America", "ATLAS_CODE"] == "USA_A"
    with pytest.raises(ValueError, match="without a region mapping"):
        map_country_names(["Atlantis"], region_map_file)


def test_iso3_stock_and_regional_levels(tmp_path, region_map_file):
    table, _ = build(
        tmp_path,
        [
            unit("BOF", "P1", "U1", "operating", 1000, start="2000", country="Germany"),
            unit("EAF", "P2", "U2", "operating", 500, start="2000", country="France"),
            unit("BOF", "P3", "U3", "operating", 2000, start="2000", country="China"),
        ],
    )
    iso3 = build_iso3_stock(table.reset_index(drop=True), region_map_file, years=[2000, 2001])
    assert set(iso3["iso3"]) == {"DEU", "FRA", "CHN"}

    remind = regional_levels(iso3, "REMIND").set_index(["region", "technology", "Year"])[
        "capacity_mt"
    ]
    assert remind[("EUR", "combined", 2001)] == pytest.approx(1.5)
    assert remind[("EUR", "BOF", 2001)] == pytest.approx(1.0)
    assert remind[("CHA", "combined", 2000)] == pytest.approx(2.0)

    atlas = regional_levels(iso3, "ATLAS")
    assert set(atlas["region"]) == {"GER_A", "FRA_A", "CHN_A"}


# ---------------------------------------------------------------- rule entry points
def test_rule_entry_points_end_to_end(tmp_path, region_map_file):
    unit_path, plant_path = write_workbooks(
        tmp_path,
        [
            unit("BOF", "P1", "U1", "operating", 1000, start="1990", country="Germany"),
            unit("EAF", "P2", "U2", "operating", 500, start="2000", country="China"),
            unit("EAF", "P3", "U3", "retired", 300, start="1995", retired="2015", country="China"),
        ],
        plant_data=[plant("P1"), plant("P2"), plant("P3")],
    )
    units_file, log_file = tmp_path / "units.parquet", tmp_path / "log.parquet"
    assert process_gem_units(str(unit_path), str(plant_path), str(units_file), str(log_file), False)

    iso3_file = tmp_path / "iso3.parquet"
    assert process_gem_capacity_iso3(str(units_file), str(region_map_file), str(iso3_file), False)

    levels_file, yearly_file, rolling_file = (
        tmp_path / n for n in ("l.parquet", "y.parquet", "r.parquet")
    )
    assert aggregate_gem_capacity_to_regional(
        str(iso3_file), str(levels_file), str(yearly_file), str(rolling_file), "REMIND", False
    )
    levels = pd.read_parquet(levels_file)
    assert set(levels["technology"]) == {"BOF", "EAF_IF", "combined"}
    world_2025 = levels[levels["Year"] == 2025].groupby("technology")["capacity_mt"].sum()
    assert world_2025["combined"] == pytest.approx(1.5)  # the retired unit is gone
    assert pd.read_parquet(rolling_file)["label"].iloc[0] == "91-95"
