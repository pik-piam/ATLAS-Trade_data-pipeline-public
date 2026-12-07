import numpy as np
import pandas as pd

from src.pre_processing.A_1_processing_regions import stack_unm49_fallbacks


def test_stack_unm49_fallbacks_keys_both_codes():
    # A_1 swaps the manual code into unm49 and keeps the pycountry code as fallback;
    # BACI uses 826 for GBR and 490 for TWN, so both codes must resolve.
    df = pd.DataFrame(
        {
            "iso3": ["GBR", "TWN", "DEU"],
            "RegionCode": ["EUR", "CHA", "EUR"],
            "unm49": ["926", "490", "276"],
            "unm49_fallback": ["826", "158", np.nan],
        }
    )
    out = stack_unm49_fallbacks(df).set_index("unm49")

    assert sorted(out.index) == ["158", "276", "490", "826", "926"]
    assert out.loc["826", "iso3"] == "GBR"
    assert out.loc["490", "RegionCode"] == "CHA"


def test_stack_unm49_fallbacks_pads_and_keeps_primary_on_clash():
    df = pd.DataFrame(
        {
            "iso3": ["BEL", "XXX"],
            "RegionCode": ["EUR", "OAS"],
            "unm49": ["058", "56"],
            # float as read back from CSV; clashes with XXX's primary code 056
            "unm49_fallback": [56.0, np.nan],
        }
    )
    out = stack_unm49_fallbacks(df).set_index("unm49")

    assert sorted(out.index) == ["056", "058"]
    assert out.loc["056", "iso3"] == "XXX"
