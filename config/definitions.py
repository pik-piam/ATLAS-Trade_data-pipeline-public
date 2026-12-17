# =========================
# 1. PATHS & CONFIGURATION
# =========================
# All filesystem paths now live in config/paths.py (single source of truth,
# incl. the ATLAS_RAW_DATA env override). The constants below are thin
# back-compat re-exports so existing `defs.RAW_FOLDER` etc. consumers keep working.
from config import paths as _paths

BASE_DIR = _paths.REPO_ROOT
RAW_FOLDER = _paths.RAW_DATA
BACI_FOLDER = _paths.BACI_HS92
BACI_FOLDER2 = _paths.BACI_HS96
BACI_TARIFFS_FOLDER = _paths.BACI_TARIFFS
UNCTAD_TRANSPORT_FOLDER = _paths.UNCTAD_TRANSPORT
OUTPUT_FOLDER = _paths.PROCESSED_DATA
FINAL_OUTPUT = _paths.MODEL_INPUTS
REGION_MAP_PATH_RAW = _paths.REGION_MAP_RAW

# =========================
# 2. YEARS & ECONOMICS
# =========================
START_YEAR = 1996
BASE_YEAR = 2015
USD_CONSTANT_YEAR = 2017  # Target year for deflator
END_YEAR = 2024

# Mapping of BACI years to available transport cost years.
# Rule-based behavior:
# - for years < 2016, use 2016 transport costs
# - for years > 2021, use 2021 transport costs
TRANSPORT_YEAR_MAPPING = {
    **{y: 2016 for y in range(START_YEAR, 2016)},
    **{y: 2021 for y in range(2022, END_YEAR + 1)},
}

# UNCTAD Transport Cost Parameter (choose one)
UNCTAD_TRANSPORT_COST_PARAM = "Ad-valorem freight rate"
UNCTAD_TRANSPORT_COST_PARAM_BACKUP = (
    "Per-unit freight rate (US$/kg)"  # Backup if Ad-valorem is missing
)
# UNCTAD_TRANSPORT_COST_PARAM = 'Transport cost intensity in US$ per ton-km'
# UNCTAD_TRANSPORT_COST_PARAM = 'Transport cost intensity in US$ per 1000 $-km'
# UNCTAD_TRANSPORT_COST_PARAM = 'Per-unit freight rate (US$/kg)'


# =========================
# 3. STEEL DEFINITIONS
# =========================
# Broad HS Chapters to load initially
HS_CHAPTERS = [26, 72, 73]
HS_CHAPTERS_SET = set(HS_CHAPTERS)

# Detailed Categorization
# Note: Keys are category names, Values are lists of HS codes (HS4 or HS6)
HS_CATEGORY_MAP = {
    "raw_material": [7201, 7202, 7203, 7205],
    "scrap": [7204],
    "semi-finished": [7206, 7207, 7224],
    "flat": [7208, 7209, 7210, 7211, 7212, 7225, 7226],
    "long": [7213, 7214, 7215, 7216, 7217, 7227, 7228, 7229],
    "stainless": [7218, 7219, 7220, 7221, 7222, 7223],
    # Specific HS6 codes for stainless pipes override general pipe categories
    "stainless_hs6": [730441, 730449, 730640, 730660],
    "pipe_and_tube": [7304, 7305, 7306, 7307],
    "structural": [7301, 7302, 7308],
    "containers_and_final": [7309, 7310, 7311, 7321, 7322, 7323, 7324],
    "industrial_hardware": [7312, 7313, 7314, 7315, 7316, 7317, 7318, 7319, 7320, 7325, 7326],
}

# =========================
# 3b. WORLDSTEEL PRODUCT DEFINITIONS
# =========================
# HS6 TO WORLDSTEEL PRODUCTION MAPPINGS
# =========================

P02_ingots = [720610, 720690, 721810, 722410]
P03_ccast = [720711, 720712, 720719, 720720, 721890, 722490]
P11_tracks = [730210, 730230, 730240, 730290]
P12_heavysec = [721631, 721632, 721633, 721640, 721650]
P13_lightsec = [721610, 721621, 721622, 722240, 722870]
P14_rebar = [721310, 721420]
P15_hotrollnonrebar = [
    721410,
    721430,
    721440,
    722210,
    722810,
    722820,
    722830,
    722840,
    722860,
    722880,
]
P16_wirerod = [721320, 721331, 721339, 721350, 722100, 722710, 722720, 722790]
P17_hotrolledplate = [
    720842,
    720843,
    720844,
    720845,
    721921,
    721922,
    721923,
    721924,
    720851,
    720852,
    720853,
    720854,
]  # 720851, 720852, 720853, 720854 not in BACI but otherwise relevant codes for hotrolled plate
P18_hotrolledcoil = [
    720821,
    720822,
    720823,
    720824,
    720890,
    721113,
    721114,
    721119,
    721911,
    721912,
    721913,
    721914,
    721990,
    722011,
    722012,
    722090,
    722530,
    722540,
    722691,
]  # 721113, 721114 not in BACI but otherwise relevant codes
P19_elsheet = [722510, 722610]
P20_tinmill = [721011, 721012, 721050, 721210]
P21_othersheet_metcoat = [
    721020,
    721039,
    721041,
    721049,
    721060,
    721090,
    721260,
    721229,
    721230,
    721250,
    722590,
    722699,
]
P22_othersheet_nonmetcoat = [721070, 721240]
P24_seamlesstubes = [730410, 730420, 730431, 730439, 730441, 730449, 730451, 730459, 730490]
P25_weldedtubes = [
    730511,
    730512,
    730519,
    730520,
    730531,
    730539,
    730590,
    730610,
    730620,
    730630,
    730640,
    730650,
    730660,
    730690,
]
P26_pigiron = [720110, 720120, 720130]
P27_driron = [720310, 720390]
P28_ironore = [260111, 260112, 260120]
NA_coldrolled_flat = [
    720911,
    720921,
    720922,
    720923,
    720924,
    720933,
    720934,
    720941,
    720942,
    720943,
    720944,
    720990,
    721121,
    721122,
    721129,
    721141,
    721149,
    721190,
    721931,
    721932,
    721933,
    721934,
    721935,
    722020,
    722520,
    722550,
    722620,
    722692,
]
NA_coldrolled_long = [721510, 721520, 721540, 721590, 721660, 721690, 722220, 722230, 722850, 7301]
NA_scrap = [720410, 720421, 720429, 720430, 720441, 720449, 720450]
NA_wire = [721711, 721712, 721713, 721719, 721733, 721739, 722300, 722910, 722920, 722990]
P04_licast = []
NA_flat = NA_coldrolled_flat + P20_tinmill + P21_othersheet_metcoat + P22_othersheet_nonmetcoat
# Adding hotrolled piling products, as they are not covered by the hotrolled long category but
# are relevant long products
NA_long = NA_coldrolled_long + NA_wire + [730110, 730120]
P01_crude = P02_ingots + P03_ccast + P04_licast
P09_hotrolled_long = (
    P11_tracks + P12_heavysec + P13_lightsec + P14_rebar + P15_hotrollnonrebar + P16_wirerod
)
P10_hotrolled_flat = P17_hotrolledplate + P18_hotrolledcoil + P19_elsheet
P08_hotrolled = P09_hotrolled_long + P10_hotrolled_flat
P23_tubular = P24_seamlesstubes + P25_weldedtubes
T05_06_longprod = P09_hotrolled_long + NA_long
T07_08_flatprod = (
    P10_hotrolled_flat + NA_flat + P20_tinmill + P21_othersheet_metcoat + P22_othersheet_nonmetcoat
)
# Adding specific HS6 codes for stainless pipes that are not covered by the general pipe
# categories but are relevant tube products.
T09_10_tubeprod = P23_tubular + [
    730711,
    730719,
    730721,
    730722,
    730723,
    730729,
    730791,
    730792,
    730793,
    730799,
]
T01_02_finished = T05_06_longprod + T07_08_flatprod + T09_10_tubeprod
T03_04_ingots = P03_ccast + P02_ingots
T11_12_pigiron = P26_pigiron
T13_14_driron = P27_driron
T15_16_ironore = P28_ironore
T17_18_scrap = NA_scrap
HS72 = [72]
HS73 = [73]
HS26 = [26]

# =========================
# HS6 TO WORLDSTEEL PRODUCTION CATEGORY DICTIONARY
# =========================

# Individual (specific) categories - processed first, no overwrites
HS_WS_Map_Individual = {
    "ingots": P02_ingots,
    "ccast": P03_ccast,
    "tracks": P11_tracks,
    "heavysec": P12_heavysec,
    "lightsec": P13_lightsec,
    "rebar": P14_rebar,
    "hotrollnonrebar": P15_hotrollnonrebar,
    "wirerod": P16_wirerod,
    "hotrolledplate": P17_hotrolledplate,
    "hotrolledcoil": P18_hotrolledcoil,
    "elsheet": P19_elsheet,
    "tinmill": P20_tinmill,
    "othersheet_metcoat": P21_othersheet_metcoat,
    "othersheet_nonmetcoat": P22_othersheet_nonmetcoat,
    "seamless-tubes": P24_seamlesstubes,
    "welded-tubes": P25_weldedtubes,
    "pigiron": P26_pigiron,
    "driron": P27_driron,
    "ironore": P28_ironore,
    "crude": P01_crude,
    "HS72": HS72,
    "HS73": HS73,
    "HS26": HS26,
    "scrap": NA_scrap,
}

# Composite (aggregate) categories - processed second, only for codes not yet mapped
HS_WS_Map_Composite = {
    "hotrolled_flat": P10_hotrolled_flat,
    "hotrolled_long": P09_hotrolled_long,
    "hotrolled": P08_hotrolled,
    "tubular": P23_tubular,
}

HS_WS_Map_hotrolled = {
    "hotrolled": P08_hotrolled,
}

# Combined map for backwards compatibility
HS_WS_Map = {**HS_WS_Map_Individual, **HS_WS_Map_Composite}

HS_WS_Map_Trade = {
    "finished": T01_02_finished,
    "longprod": T05_06_longprod,
    "flatprod": T07_08_flatprod,
    "tubeprod": T09_10_tubeprod,
    "ingots": T03_04_ingots,
    "pigiron": T11_12_pigiron,
    "driron": T13_14_driron,
    "ironore": T15_16_ironore,
    "scrap": T17_18_scrap,
}


# =========================
# 4. UNCTAD CONFIGURATION
# =========================

# Years to filter from raw data
UNCTAD_YEARS = [2016, 2017, 2018, 2019, 2020, 2021]

# Calculate available transport years (from UNCTAD data)
AVAILABLE_TRANSPORT_YEARS = set(UNCTAD_YEARS)

# Years to include in the Multi-Year Weighted Average
MULTIYEAR_AVG_YEARS = [2017, 2018, 2019, 2020, 2021]

# Columns to keep from raw UNCTAD data
UNCTAD_KEY_COLUMNS = [
    "FOB value (US$)",
    "Transport expenditure (US$)",
    "Per-unit freight rate (US$/kg)",
    "Transport work in ton-km",
    "Transport work in 1000 $-km",
    "Transport cost intensity in US$ per ton-km",
    "Transport cost intensity in US$ per 1000 $-km",
    "Kilograms",
    "Ad-valorem freight rate",
    "Unit value (US$/kg)",
]

# UNM49 Codes to exclude (Regions/Aggregates)
UNCTAD_EXCLUDE_ORIG_DEST = {
    "0",
    "0000",
    "5100",
    "5110",
    "5120",
    "5121",
    "5122",
    "5123",
    "5124",
    "5200",
    "5210",
    "5220",
    "5221",
    "5222",
    "5223",
    "5300",
    "5310",
    "5320",
    "5330",
    "5340",
    "5350",
    "5400",
    "5410",
    "5420",
    "5430",
    "5440",
    "5500",
    "5600",
    "5702",
    "5703",
    "5704",
    "5705",
    "5706",
    "5900",
    "1400",
    "1410",
    "1411",
    "1412",
    "1420",
    "1430",
    "1431",
    "1432",
    "1433",
    "1434",
    "1435",
    "1450",
    "1460",
    "1500",
    "1520",
    "1530",
    "1540",
    "1550",
    "1560",
    "1600",
    "1601",
    "1610",
    "1611",
    "1612",
    "1613",
    "1614",
    "1615",
    "1620",
    "1630",
    "1631",
    "1632",
    "1633",
    "1640",
    "1641",
    "1642",
    "1643",
    "1700",
    "2020",
    "2370",
    "2371",
    "2372",
    "2373",
    "2374",
    "2411",
    "2412",
    "2413",
    "2415",
    "2420",
    "2422",
    "2423",
    "2611",
    "2621",
    "2622",
    "2623",
    "2624",
    "2711",
    "3412",
    "3905",
    "3916",
    "3919",
}

# NOTE: The former UNCTAD_KEEP_HS4 / UNCTAD_KEEP_HS2 keep-lists were removed. The HS keep-lists
# are now defined once in config.yaml (unctad.hs_codes_* + unctad.active_hs_code_lists) and read
# via src/utils.py (get_all_hs4_codes / get_all_hs2_codes / get_active_hs4_codes).


def get_used_hs4_codes():
    """
    Extract unique HS4 codes from the HS6 codes in HS_WS_Map_Individual.
    Converts HS6 codes to HS4 by dividing by 100 (extracting first 4 digits).
    This ensures transport cost filtering aligns exactly with product definitions.

    Returns:
    --------
    set
        Unique HS4 codes derived from HS6 definitions in HS_WS_Map_Individual
    """
    hs4_codes = set()

    # Iterate through all HS6 code lists in HS_WS_Map_Individual
    for category_name, hs6_codes in HS_WS_Map_Individual.items():
        for hs6_code in hs6_codes:
            try:
                hs4_code = int(hs6_code) // 100
                hs4_codes.add(hs4_code)
            except (ValueError, TypeError):
                # Skip non-numeric codes
                continue

    return hs4_codes


# =========================
# 5. HIERARCHY DEFINITIONS FOR CONSTRAINED ANALYSIS
# =========================

# ================================================================================
# P CATEGORY HIERARCHY FOR REGRESSION ANALYSIS
# ================================================================================
# Maps high-level P categories to their component P categories
# Used for least-squares regression to test hierarchical alignment

P_HIERARCHY = {
    "P01": ["P02", "P03", "P04"],  # Crude: ingots, ccast, licast
    "P08": ["P09", "P10"],  # Hotrolled: long + flat
    "P09": [
        "P11",
        "P12",
        "P13",
        "P14",
        "P15",
        "P16",
    ],  # Hotrolled long: tracks, heavysec, lightsec, rebar, hotrollnonrebar, wirerod
    "P10": [
        "P17",
        "P18",
        "P19",
        "P20",
        "P21",
        "P22",
    ],  # Hotrolled flat: hotrolledplate, hotrolledcoil, elsheet, tinmill, othersheet_metcoat, othersheet_nonmetcoat
    "P23": ["P24", "P25"],  # Tubular: seamlesstubes, weldedtubes
}

# P category descriptions for reference
P_CATEGORY_NAMES = {
    "P01": "crude",
    "P02": "ingots",
    "P03": "ccast",
    "P04": "licast",
    "P08": "hotrolled",
    "P09": "hotrolled_long",
    "P10": "hotrolled_flat",
    "P11": "tracks",
    "P12": "heavysec",
    "P13": "lightsec",
    "P14": "rebar",
    "P15": "hotrollnonrebar",
    "P16": "wirerod",
    "P17": "hotrolledplate",
    "P18": "hotrolledcoil",
    "P19": "elsheet",
    "P20": "tinmill",
    "P21": "othersheet_metcoat",
    "P22": "othersheet_nonmetcoat",
    "P23": "tubular",
    "P24": "seamless-tubes",
    "P25": "welded-tubes",
    "P26": "pigiron",
    "P27": "driron",
    "P28": "ironore",
}
