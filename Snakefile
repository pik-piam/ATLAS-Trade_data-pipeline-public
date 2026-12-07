"""
ATLAS Trade Data Pipeline - Modular Snakemake Workflow
Organized by Year and HS2 Chapter for parallelization

Data structure:
- A_2: BACI_steel_trade_iso3_HS{hs}_Y{year}.parquet (90 files: 3 chapters × 30 years)
- A_3b: UNCTAD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet (90 files)
- A_3c: UNCTAD_regional_transport_costs_steel_HS{hs}_Y{year}.parquet (90 files)
- A_3d: merged_bilateral_trade_with_transport_costs_iso3_HS{hs}_Y{year}.parquet (90 files)
- A_3e: categorised_bilateral_trade_and_transport_costs_iso3_HS{hs}_Y{year}.parquet (90 files)
- A_3f: categorised_regional_bilateral_trade_and_transport_costs.parquet (combined)
- A_9: GSCT supply curves (CSV creation, processing, plots)
- A_10: TRACE supply curves (processing, plots)

Execution:
    snakemake --cores all              # Run all stages in parallel by year/chapter
    snakemake --cores 1 rule_name      # Run specific rule
    snakemake --dry-run                # Dry run
    snakemake --dag | dot -Tpng > dag.png  # Visualize DAG
"""

import os

# ============================================================================
# CONFIGURATION
# ============================================================================

configfile: "config.yaml"

# --- Path handling -----------------------------------------------------------
# Every filesystem location comes from the single authority config/paths.py
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(workflow.snakefile)))
from config import paths as P

# Relocatable roots + named raw datasets, as POSIX strings for Snakemake rule paths.
BACI_HS96 = P.BACI_HS96.as_posix()
BACI_TARIFFS = P.BACI_TARIFFS.as_posix()
UNCTAD_TRANSPORT = P.UNCTAD_TRANSPORT.as_posix()
OECD_ITIC_BULK = P.OECD_ITIC_BULK.as_posix()
WORLDSTEEL = P.WORLDSTEEL.as_posix()
CBAM_CO2 = P.CBAM_CO2.as_posix()

# In-repo roots stay repo-relative so the Snakemake DAG cache + DVC lock are preserved.
PD = P.PROCESSED_DATA_REL
MI = P.MODEL_INPUTS_REL
VIS = P.VISUALISATION_REL
LOGS = P.LOGS_REL
# Sibling repo receiving model_inputs copies (relative default; ATLAS_TRADE_REPO to relocate).
EXT = P.ATLAS_TRADE.as_posix()
EXT_MI = P.ATLAS_TRADE_MODEL_INPUTS.as_posix()

# Create output directories if they don't exist
for dir_path in [PD, MI, LOGS]:
    os.makedirs(dir_path, exist_ok=True)


START_YEAR = config["years"]["start"] # Years configuration (from config.yaml)
END_YEAR = config["years"]["end"] # Years configuration (from config.yaml)
TRANSPORT_YEARS = config["transport_years"]
TARIFF_YEARS = config["tariff_years"]
REGION_TYPES = config.get("region_types", ["REMIND", "ATLAS"])  # Region types for A_3f aggregation

# Region resolution of the remind-mfa steel data.
STEEL_MFA_REGION_RESOLUTION = config["steel_mfa"]["region_resolution"]
if STEEL_MFA_REGION_RESOLUTION not in ("iso3", "H12"):
    raise ValueError(
        f"steel_mfa.region_resolution must be 'iso3' or 'H12', got '{STEEL_MFA_REGION_RESOLUTION}'"
    )
MFA_REGION_TYPES = (
    REGION_TYPES
    if STEEL_MFA_REGION_RESOLUTION == "iso3"
    else [region_type for region_type in REGION_TYPES if region_type != "ATLAS"]
)

# A_6d available scrap outputs: with H12 MFA data only the REMIND table (no ISO3 / ATLAS table).
A_6D_DIR = PD + "/A_6d_REMIND-MFA_available_scrap"
A_6D_OUTPUTS = {
    "remind": A_6D_DIR + "/A_6d_REMIND-MFA_available_scrap_REMIND.parquet",
    "remind_ext": EXT + "/data/model_inputs/A_6d_REMIND-MFA_available_scrap_REMIND.parquet",
}
if STEEL_MFA_REGION_RESOLUTION == "iso3":
    A_6D_OUTPUTS.update({
        "iso3": A_6D_DIR + "/A_6d_REMIND-MFA_available_scrap_iso3.parquet",
        "atlas": A_6D_DIR + "/A_6d_REMIND-MFA_available_scrap_ATLAS.parquet",
        "atlas_ext": EXT + "/data/model_inputs/A_6d_REMIND-MFA_available_scrap_ATLAS.parquet",
    })
A_6D_OUTPUT_FLAGS = " ".join(
    f"--output-{name.replace('_', '-')} {{output.{name}}}" for name in A_6D_OUTPUTS
)

def get_available_baci_years(start_year, end_year):
    """Return only BACI years that have a matching raw input file."""
    baci_dir = P.BACI_HS96
    available_years = []
    for csv_file in baci_dir.glob("BACI_HS96_Y*_V202601.csv"):
        try:
            year = int(csv_file.stem.split("_Y")[1].split("_V")[0])
        except (IndexError, ValueError):
            continue
        if start_year <= year <= end_year:
            available_years.append(year)
    return sorted(available_years)

BACI_YEARS = get_available_baci_years(START_YEAR, END_YEAR)
HS_CHAPTERS = config["hs_chapters"]  # From config.yaml: [26, 72, 73]
WS_PRODUCT_CATEGORIES = config["ws_product_categories"]  # WorldSteel product categories for A_4

# REMIND steel demand scenarios
REMIND_SCENARIOS = config["remind"]["scenarios"]
REMIND_INPUT_DIR = P.REMIND_INPUT.as_posix()
REMIND_MR_DRIVERS_DIR = P.REMIND_MR_DRIVERS.as_posix()

# Steelmaking-capacity raw data (A_5e GEM); file names come from config.yaml. (OECD capacity, formerly a
# pipeline stage, is processed outside the pipeline in helper/A_5_OECD/.)
GEM_STEEL_UNIT_FILE = P.GEM_TRACKER.as_posix() + "/" + config["gem_capacity"]["steel_unit_file"]
GEM_PLANT_FILE = P.GEM_TRACKER.as_posix() + "/" + config["gem_capacity"]["plant_file"]

# MFA fabrication data
MFA_STEEL_INPUT_FILE = (P.MFA_INPUT_DIRECTORY / "steel" / "steel_market__manufacturing.csv").as_posix()
MFA_SCRAP_PRODUCTION_FILE = (P.MFA_INPUT_DIRECTORY / "steel" / "scrap_pool__steel_production_scrap_based.csv").as_posix()
MFA_SCRAP_EXCESS_FILE = (P.MFA_INPUT_DIRECTORY / "steel" / "scrap_pool__excess_scrap.csv").as_posix()
MFA_EOL_SCRAP_PRE_TRADE_FILE = (P.MFA_INPUT_DIRECTORY / "steel" / "eol_management__scrap_market.csv").as_posix()
MFA_EOL_SCRAP_POST_TRADE_FILE = (P.MFA_INPUT_DIRECTORY / "steel" / "scrap_market__scrap_pool.csv").as_posix()
PLASTICS_FAB_FILE =(P.MFA_INPUT_DIRECTORY / "plastics" / "primary_market__fabrication.csv").as_posix()
PLASTICS_PROD_FILE = (P.MFA_INPUT_DIRECTORY / "plastics" / "production_by_region_year.csv").as_posix()

# ETS price projections data
ETS_PRICE_FILE = P.ETS_PRICE.as_posix()
ETS_CBAM_FACTOR_FILE = P.ETS_CBAM_FACTOR.as_posix()
ETS_YEARS = range(config["ets"]["years"]["start"], config["ets"]["years"]["end"] + 1)

# GSCT data
GSCT_INPUT_EXCEL = P.GSCT_INPUT_EXCEL.as_posix()

# TRACE data
TRACE_INPUT_DIR = P.TRACE_INPUT.as_posix()
TRACE_DEFAULT_YEAR = config["trace"]["default_year"]
TRACE_FALLBACK_YEAR = config["trace"]["fallback_year"]

# Steel-iq grey supply curves data
STEEL_IQ_INPUT_DIR = P.STEEL_IQ_INPUT.as_posix()
ROUTE_GROUPS = list(config["steel_iq"]["route_groups"].keys())
# A_11d-only route groups (steel_iq.projection.target_groups): reuse the A_11a plants of the mapped
# route group, with their own quantity target. Only A_11d runs for them (no A_11a/b/c/A_7b).
A11D_TARGET_GROUPS = dict(config["steel_iq"]["projection"].get("target_groups", {}) or {})
A11D_ROUTE_GROUPS = ROUTE_GROUPS + [g for g in A11D_TARGET_GROUPS if g not in ROUTE_GROUPS]

# MIC3 (FORECAST) cost shifts for the Steel-iq curves (A_12a -> A_11d mic3_* tracks). Disabled:
# A_11d has no MIC3 input and needs no MIC3 files.
MIC3_ENABLED = bool(config.get("mic3", {}).get("enabled", False))
MIC3_INPUT_DIR = (P.MIC3_INPUT / config.get("mic3", {}).get("input_set", "")).as_posix()
MIC3_DELTAS = PD + "/A_12_mic3/A_12a_mic3_steel_cost_deltas.csv"

# Disambiguate adjacent {region_type}_{route_group} wildcards in A_11 output paths - both
# region_type ("REMIND") and route_group ("fossil_unabated") can contain underscores, so without
# an explicit constraint Snakemake's greedy matching mis-splits e.g. "REMIND_fossil_unabated" as
# region_type="REMIND_fossil", route_group="unabated".
wildcard_constraints:
    region_type="|".join(REGION_TYPES),
    route_group="|".join(A11D_ROUTE_GROUPS),


# ============================================================================
# HELPER FUNCTION: Map BACI years to transport years using config
# ============================================================================
def get_transport_year(baci_year):
    """
    For a given BACI year, find the corresponding transport year using config mapping.
    
    Logic:
    - Years in transport_years use themselves
    - Years outside that range are mapped according to transport_year_mapping in config.yaml
    - Format: transport_year_mapping has entries like "1995-2015": 2016, "2022-2024": 2021
    """
    baci_year = int(baci_year)
    
    # If year is already in available transport years, use it
    if baci_year in TRANSPORT_YEARS:
        return baci_year
    
    # Check config mapping for range-based mappings
    mapping = config.get("transport_year_mapping", {})
    for year_range, target_year in mapping.items():
        if "-" in year_range:
            start, end = map(int, year_range.split("-"))
            if start <= baci_year <= end:
                return target_year
    
    # Fallback (should not reach here if config is correct)
    return min(TRANSPORT_YEARS, key=lambda x: (abs(x - baci_year), -(x - baci_year)))

# ============================================================================
# HELPER FUNCTION: Map BACI years to tariff years using config
# ============================================================================
def get_tariff_year(baci_year):
    """
    For a given BACI year, find the corresponding tariff year using config mapping.
    
    Logic:
    - Years in tariff_years use themselves
    - Years outside that range are mapped according to tariff_year_mapping in config.yaml
    - Format: tariff_year_mapping has entries like "1995-2003": 2001, "2020-2024": 2019
    """
    baci_year = int(baci_year)
    
    # If year is already in available tariff years, use it
    if baci_year in TARIFF_YEARS:
        return baci_year
    
    # Check config mapping for range-based mappings
    mapping = config.get("tariff_year_mapping", {})
    for year_range, target_year in mapping.items():
        if "-" in year_range:
            start, end = map(int, year_range.split("-"))
            if start <= baci_year <= end:
                return target_year
    
    # Fallback: nearest neighbor
    return min(TARIFF_YEARS, key=lambda x: (abs(x - baci_year), -(x - baci_year)))

# ============================================================================
# TARGET RULE (defines final outputs)
# ============================================================================

rule all:
    """Define the final outputs of the complete pipeline."""
    input:
        # Region mapping (A_1)
        PD + "/Remind_H12_unm49_iso3_region_mapping.csv",
        PD + "/Remind_H12_unm49_iso3_region_mapping.json",
        # Enhanced region mapping (A_1b) - REMIND + ATLAS
        PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.json",
        
        # BACI filtering (A_2a) - split by year and HS chapter
        expand(PD + "/A_2a_BACI_steel_trade/A_2a_BACI_steel_trade_iso3_HS{hs}_Y{year}.parquet", 
               year=BACI_YEARS, hs=HS_CHAPTERS),
        
        # BACI tariffs filtering (A_2b) - split by year and HS chapter
        expand(PD + "/A_2b_BACI_tariffs_steel/A_2b_BACI_tariffs_steel_HS{hs}_Y{year}.parquet",
               year=TARIFF_YEARS, hs=HS_CHAPTERS),
        
        # BACI with tariffs (A_2c) - split by year and HS chapter
        expand(PD + "/A_2c_BACI_trade_with_tariffs/A_2c_BACI_trade_with_tariffs_HS{hs}_Y{year}.parquet",
               year=BACI_YEARS, hs=HS_CHAPTERS),
        
        # UNCTAD steel filtering (A_3b) - split by year and HS chapter
        expand(PD + "/A_3b_UNCTAD_trans_costs_fltrd/A_3b_UNCTAD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet",
               year=TRANSPORT_YEARS, hs=HS_CHAPTERS),
        
        # UNCTAD aggregation (A_3c) - split by year and HS chapter
        expand(PD + "/A_3c_UNCTAD_reg_trans_costs/A_3c_UNCTAD_regional_transport_costs_steel_HS{hs}_Y{year}.parquet",
               year=TRANSPORT_YEARS, hs=HS_CHAPTERS),
        
        # BACI-UNCTAD merge (A_3d) - split by year and HS chapter
        expand(PD + "/A_3d_merged_trade/A_3d_merged_bilateral_trade_with_transport_costs_iso3_HS{hs}_Y{year}.parquet",
               year=BACI_YEARS, hs=HS_CHAPTERS),
        
        # Categorisation (A_3e) - split by year and HS chapter
        expand(PD + "/A_3e_categorised_trade/A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs}_Y{year}.parquet",
               year=BACI_YEARS, hs=HS_CHAPTERS),
        
        # Regional aggregation (A_3f) - combined final output for each region type
        expand(MI + "/A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(EXT_MI + "/A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet",
               region_type=REGION_TYPES),

        # Export product-mix index (A_3h) - per region type
        expand(MI + "/A_3h_export_mix_index_{region_type}.parquet", region_type=REGION_TYPES),
        expand(EXT + "/data/model_inputs/A_3h_export_mix_index_{region_type}.parquet",
               region_type=REGION_TYPES),

        # A_3d2 cross-country correction (production A_3d correction pass) - audit logs
        expand(PD + "/A_3d2_cross_country_corrected_trade/A_3d2_cross_country_audit_log_HS{hs}.parquet",
               hs=HS_CHAPTERS),

        # A_3e1 / A_3f1 residual-outlier side reports
        expand(PD + "/A_3e1_residual_outliers/A_3e1_residual_outliers_HS{hs}.parquet",
               hs=HS_CHAPTERS),
        expand(PD + "/A_3f1_residual_outliers/A_3f1_residual_outliers_{region_type}.parquet",
               region_type=REGION_TYPES),

        # Steel production (A_4) - two-step workflow
        # A_4a: ISO3-level files (by category)
        expand(PD + "/A_4_steel_production_iso3/A_4_steel_production_iso3_{category}.parquet",
               category=WS_PRODUCT_CATEGORIES),
        # A_4b: Regional aggregation (combined output per region type)
        expand(MI + "/A_4_steel_production_categorised_region_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(EXT_MI + "/A_4_steel_production_categorised_region_{region_type}.parquet",
               region_type=REGION_TYPES),
        
        # REMIND steel demand (A_5) - two-step workflow
        # A_5a: Scenario-level files (by scenario)
        expand(PD + "/A_5a_REMIND_steel_data/A_5a_steel_data_{scenario}.parquet",
               scenario=REMIND_SCENARIOS),
        # A_5b: Regional aggregation (combined output)
        MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
        EXT_MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
        # A_5b: ATLAS regional aggregation (MFA-demand-weighted downscaling, needs ISO3 MFA data)
        *([
            MI + "/A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet",
            EXT_MI + "/A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet",
            PD + "/A_5b_ATLAS_regional_dri_share_and_steel_demand_iso3.parquet",
        ] if "ATLAS" in MFA_REGION_TYPES else []),

        # Steelmaking capacity (A_5e GEM): regional levels + growth tables
        PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_units.parquet",
        PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_units_log.parquet",
        PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_iso3.parquet",
        expand(PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_{region_type}.parquet", region_type=REGION_TYPES),
        expand(PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_rolling5y_growth_{region_type}.parquet",
               region_type=REGION_TYPES),

        # Income-group CAGR bounds from GEM capacity (A_5c) and the capped REMIND trajectories (A_5d)
        PD + "/A_5c_historical_income_cagr_bounds/A_5c_income_cagr_bounds.parquet",
        MI + "/A_5d_REMIND_income_capped_dri_share_and_steel_demand.parquet",
        # A_5d ATLAS reuses the A_5b ATLAS MFA-weighted downscaling (needs ISO3 MFA data)
        *([MI + "/A_5d_ATLAS_income_capped_dri_share_and_steel_demand.parquet"]
          if "ATLAS" in MFA_REGION_TYPES else []),

        # MFA fabrication (A_6)
        MI + "/A_6_MFA_fabrication_data.parquet",
        # MFA fabrication regional aggregation (A_6b) - per region type
        expand(MI + "/A_6b_MFA_fabrication_data_{region_type}.parquet",
               region_type=MFA_REGION_TYPES),
        expand(EXT_MI + "/A_6b_MFA_fabrication_data_{region_type}.parquet",
               region_type=MFA_REGION_TYPES),

        # Plastics remind-mfa ingest (A_4c production, A_6c fabrication demand)
        MI + "/A_4c_plastics_production_REMIND.parquet",
        EXT_MI + "/A_4c_plastics_production_REMIND.parquet",
        MI + "/A_6c_plastics_fabrication_data_REMIND.parquet",
        EXT_MI + "/A_6c_plastics_fabrication_data_REMIND.parquet",

        # REMIND-MFA available scrap (A_6d): BOF + EAF scrap (excess/EOL as extra columns),
        # ISO3 + REMIND + ATLAS (with H12 MFA data only REMIND)
        *A_6D_OUTPUTS.values(),

        # CBAM CO2 intensity merge (A_7)
        MI + "/A_7_CBAM_merged.parquet",
        EXT_MI + "/A_7_CBAM_merged.parquet",
        # A_7: ATLAS mirror (pragmatic ATLAS region expansion)
        MI + "/A_7_CBAM_merged_ATLAS.parquet",
        EXT_MI + "/A_7_CBAM_merged_ATLAS.parquet",

        # EU ETS price projections (A_8)
        MI + "/A_8_EU_ETS_price_projections.parquet",
        EXT_MI + "/A_8_EU_ETS_price_projections.parquet",
        
        # GSCT supply curves (A_9)
        PD + "/A_9a_gsct/gsct_grey_steel_supply_curves.csv",
        expand(PD + "/A_9a_gsct/A_9b_gsct_supply_curve_points_{region_type}.parquet", region_type=REGION_TYPES),
        expand(MI + "/A_9b_gsct_supply_curve_params_{region_type}.parquet", region_type=REGION_TYPES),
        expand(VIS + "/A_9a_gsct/A_9c_gsct_supply_curves_{region_type}_plots.pdf", region_type=REGION_TYPES),
        EXT + "/data/processed_data/A_9a_gsct/gsct_grey_steel_supply_curves.csv",
        expand(EXT_MI + "/A_9b_gsct_supply_curve_params_{region_type}.parquet", region_type=REGION_TYPES),

        # Steel-iq grey supply curves (A_11) - fossil_unabated / scrap_eaf / combined
        expand(PD + "/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),
        expand(PD + "/A_11a_steel_iq/A_11b_steel_iq_supply_curve_points_{region_type}_{route_group}.parquet",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),
        expand(MI + "/A_11b_steel_iq_supply_curve_params_{region_type}_{route_group}.parquet",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),
        expand(VIS + "/A_11a_steel_iq/A_11c_steel_iq_supply_curves_{region_type}_{route_group}_plots",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),
        expand(EXT + "/data/processed_data/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),

        # Steel-iq bottom-up CO2 intensity (A_7b) - alternative/companion to A_7_CBAM
        expand(MI + "/A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),
        expand(EXT_MI + "/A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),

        # Steel-iq best-fit selection + REMIND/ATLAS future-year projections (A_11d) --
        # independent of A_11b, reads A_11a's merged CSV directly.
        expand(PD + "/A_11_steel_iq/A_11d_steel_iq_supply_curve_fit_summary_{region_type}_{route_group}.parquet",
               region_type=MFA_REGION_TYPES, route_group=A11D_ROUTE_GROUPS),
        expand(MI + "/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet",
               region_type=MFA_REGION_TYPES, route_group=A11D_ROUTE_GROUPS),
        expand(EXT_MI + "/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet",
               region_type=MFA_REGION_TYPES, route_group=A11D_ROUTE_GROUPS),

        # Steel-iq bottom-up CO2 intensity (A_7b) - alternative/companion to A_7_CBAM
        expand(MI + "/A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),
        expand(EXT_MI + "/A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet",
               region_type=REGION_TYPES, route_group=ROUTE_GROUPS),

        # Steel-iq best-fit selection + REMIND/ATLAS future-year projections (A_11d) --
        # independent of A_11b, reads A_11a's merged CSV directly.
        expand(PD + "/A_11_steel_iq/A_11d_steel_iq_supply_curve_fit_summary_{region_type}_{route_group}.parquet",
               region_type=MFA_REGION_TYPES, route_group=A11D_ROUTE_GROUPS),
        expand(MI + "/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet",
               region_type=MFA_REGION_TYPES, route_group=A11D_ROUTE_GROUPS),
        expand(EXT_MI + "/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet",
               region_type=MFA_REGION_TYPES, route_group=A11D_ROUTE_GROUPS),

        # TRACE supply curves (A_10a/A_10b) - unified REMIND + ATLAS workflow
        expand(PD + "/A_10_trace/A_10a_trace_supply_curves_tidy_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(PD + "/A_10_trace/A_10a_trace_supply_curves_aggregated_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(PD + "/A_10_trace/A_10a_trace_supply_curves_fit_summary_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(MI + "/A_10a_trace_supply_curves_selected_fit_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(VIS + "/A_10_trace/A_10b_trace_supply_curves_plots_{region_type}.pdf",
               region_type=REGION_TYPES),
        expand(EXT_MI + "/A_10a_trace_supply_curves_aggregated_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(EXT_MI + "/A_10a_trace_supply_curves_fit_summary_{region_type}.parquet",
               region_type=REGION_TYPES),
        expand(EXT_MI + "/A_10a_trace_supply_curves_selected_fit_{region_type}.parquet",
               region_type=REGION_TYPES),


# ============================================================================
# STAGE A_1: REGION MAPPING
# ============================================================================

rule a_1_region_mapping:
    """
    Process region mapping data.
    
    Output: ISO3, Remind, and H12 region mappings in CSV and JSON formats
    """
    input:
        script="scripts/run_a1_region_mapping.py",
        src="src/pre_processing/A_1_processing_regions.py",
    output:
        csv=PD + "/Remind_H12_unm49_iso3_region_mapping.csv",
        json=PD + "/Remind_H12_unm49_iso3_region_mapping.json",
    log:
        "logs/a_1_region_mapping.log"
    shell:
        "pixi run python scripts/run_a1_region_mapping.py > {log} 2>&1"


# ============================================================================
# STAGE A_1b: ENHANCED REGION MAPPING (REMIND + ATLAS)
# ============================================================================

rule a_1b_region_mapping_atlas:
    """
    Enhance REMIND H12 region mapping with ATLAS_CODE from ATLAS28_REMIND12.
    
    Input: REMIND H12 mapping from A_1, ATLAS28_REMIND12 raw mapping
    Output: Combined mapping with both RegionCode and ATLAS_CODE columns
    """
    input:
        remind_mapping=PD + "/Remind_H12_unm49_iso3_region_mapping.csv",
        script="scripts/run_a1b_region_mapping_ATLAS.py",
        src="src/pre_processing/A_1b_processing_regions_ATLAS.py",
    output:
        csv=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        json=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.json",
        csv_ext=EXT_MI + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
    log:
        "logs/a_1b_region_mapping_atlas.log"
    shell:
        "pixi run python scripts/run_a1b_region_mapping_ATLAS.py {output.csv_ext} > {log} 2>&1"


# ============================================================================
# STAGE A_2: BACI FILTERING (by year and HS chapter)
# ============================================================================

rule a_2_baci_filtering_bulk:
    """
    Bulk-filter one BACI trade year's raw CSV to all HS chapters in config.yaml, in a
    single streamed pass over the network share.

    Collapses the 5 independent full-file network reads a_2_baci_filtering previously did
    per year (one per HS chapter) into 1 read per BACI year. Region mapping stays in
    a_2_baci_filtering (not here) so region-map edits don't force re-reading the raw
    file from Q: again.

    Input: Raw BACI trade data (HS96 V202601)
    Output: Local parquet, all 5 configured HS chapters, still keyed by raw UNM49 i/j codes.
    """
    input:
        baci_data=BACI_HS96 + "/BACI_HS96_Y{year}_V202601.csv",
        script="scripts/run_a2_baci_filtering_bulk.py",
        src="src/pre_processing/A_2_BACI_filtering_bulk.py",
    params:
        year="{year}",
    resources:
        network_io=1,
    output:
        PD + "/A_2a_BACI_steel_trade_bulk_fltrd/A_2a_BACI_steel_trade_bulk_filtered_Y{year}.parquet"
    log:
        "logs/a_2_baci_filtering_bulk_Y{year}.log"
    shell:
        "pixi run python scripts/run_a2_baci_filtering_bulk.py {input.baci_data} {output} {params.year} > {log} 2>&1"


rule a_2_baci_filtering:
    """
    Filter the bulk-filtered BACI trade parquet for one HS2 chapter (Parquet predicate
    pushdown, not a full load) and map exporter/importer UNM49 codes to regions.

    Input: Local bulk parquet from a_2_baci_filtering_bulk, combined region mapping.
    Output: Filtered steel trade data by ISO3 countries with both REMIND and ATLAS regions
    """
    input:
        baci_data=PD + "/A_2a_BACI_steel_trade_bulk_fltrd/A_2a_BACI_steel_trade_bulk_filtered_Y{year}.parquet",
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        script="scripts/run_a2_baci_filtering_by_year_hs.py",
        src=["src/pre_processing/A_2_BACI_filtering.py", "src/utils.py"],
    params:
        year="{year}",
        hs_chapter="{hs}",
        region_col="RegionCode",
    output:
        PD + "/A_2a_BACI_steel_trade/A_2a_BACI_steel_trade_iso3_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_2_baci_filtering_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a2_baci_filtering_by_year_hs.py {input.baci_data} {input.region_map} {output} {params.year} {params.hs_chapter} {params.region_col} > {log} 2>&1"


# ============================================================================
# STAGE A_2b: BACI TARIFFS FILTERING (by year and HS chapter)
# ============================================================================

rule a_2b_tariffs_filtering_bulk:
    """
    Bulk-filter one tariff year's raw BACI file to all HS chapters in config.yaml, in a
    single streamed pass over the network share.

    Collapses the 5 independent full-file network reads a_2b_tariffs_filtering previously
    did per year (one per HS chapter) into 1 read per tariff year. Region mapping stays in
    a_2b_tariffs_filtering (not here) so region-map edits don't force re-reading the raw
    file from Q: again.

    Input: Raw BACI tariff data (mmhs6_{year}.csv)
    Output: Local parquet, all 5 configured HS chapters, still keyed by raw ISO3 i/j codes.
    """
    input:
        tariff_data=BACI_TARIFFS + "/mmhs6_{year}.csv",
        script="scripts/run_a2b_baci_tariffs_filtering_bulk.py",
        src="src/pre_processing/A_2b_BACI_tariffs_filtering_bulk.py",
    params:
        year="{year}",
    resources:
        network_io=1,
    output:
        PD + "/A_2b_BACI_tariffs_bulk_fltrd/A_2b_BACI_tariffs_bulk_filtered_Y{year}.parquet"
    log:
        "logs/a_2b_tariffs_filtering_bulk_Y{year}.log"
    shell:
        "pixi run python scripts/run_a2b_baci_tariffs_filtering_bulk.py {input.tariff_data} {output} {params.year} > {log} 2>&1"


rule a_2b_tariffs_filtering:
    """
    Filter the bulk-filtered BACI tariff parquet for one HS2 chapter (Parquet predicate
    pushdown, not a full load) and map exporter/importer ISO3 codes to regions.

    Input: Local bulk parquet from a_2b_tariffs_filtering_bulk, combined region mapping.
    Output: Filtered tariff data by ISO3 exporter/importer pairs with both REMIND and ATLAS regions
    """
    input:
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        tariff_data=PD + "/A_2b_BACI_tariffs_bulk_fltrd/A_2b_BACI_tariffs_bulk_filtered_Y{year}.parquet",
        script="scripts/run_a2b_baci_tariffs_filtering_by_year_hs.py",
        src=["src/pre_processing/A_2b_BACI_tariffs_filtering_mapping.py", "src/utils.py"],
    params:
        year="{year}",
        hs_chapter="{hs}",
        region_col="RegionCode",
    output:
        PD + "/A_2b_BACI_tariffs_steel/A_2b_BACI_tariffs_steel_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_2b_tariffs_filtering_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a2b_baci_tariffs_filtering_by_year_hs.py {input.tariff_data} {input.region_map} {output} {params.year} {params.hs_chapter} {params.region_col} > {log} 2>&1"


# ============================================================================
# STAGE A_2c: BACI-TARIFFS MERGE (by year and HS chapter)
# ============================================================================

rule a_2c_baci_tariffs_merge:
    """
    Merge BACI trade data with tariff data by year and HS2 chapter.
    
    Input: Filtered BACI trade (year/HS), tariff data (mapped year/HS)
    Output: Bilateral trade with tariffs (year/HS)
    
    For years without tariff data (most years), uses year mapping from config.yaml:
    - 1995-2003 -> 2001 tariff data
    - 2004-2006 -> 2004 tariff data
    - ... (nearest year between available tariff years)
    - 2020-2024 -> 2019 tariff data
    
    Missing tariffs (where a triplet doesn't appear in tariff data) are filled with 0.
    """
    input:
        baci=PD + "/A_2a_BACI_steel_trade/A_2a_BACI_steel_trade_iso3_HS{hs}_Y{year}.parquet",
        tariffs=lambda wildcards: PD + f"/A_2b_BACI_tariffs_steel/A_2b_BACI_tariffs_steel_HS{wildcards.hs}_Y{get_tariff_year(wildcards.year)}.parquet",
        script="scripts/run_a2c_baci_trade_with_tariffs_by_year_hs.py",
        src="src/pre_processing/A_2c_BACI_trade_with_tariffs.py",
    params:
        year="{year}",
        hs_chapter="{hs}",
        tariff_year=lambda wildcards: get_tariff_year(wildcards.year),
    output:
        PD + "/A_2c_BACI_trade_with_tariffs/A_2c_BACI_trade_with_tariffs_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_2c_baci_tariffs_merge_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a2c_baci_trade_with_tariffs_by_year_hs.py {input.baci} {input.tariffs} {output} {params.year} {params.hs_chapter} {params.tariff_year} > {log} 2>&1"


# ============================================================================
# STAGE A_3a: UNCTAD FILTERING (Raw Data Extraction) - NOT BY YEAR/HS
# ============================================================================

rule a_3a_unctad_filtering:
    """
    Download and filter UNCTAD transport cost data for years 2016-2021.
    
    Note: If output files already exist, this rule won't re-run (use --force to override).
    This avoids re-downloading massive files when they're already cached.
    
    Output: Filtered transport cost CSV files for each year
    """
    resources:
        network_io=1,
    output:
        expand(UNCTAD_TRANSPORT + "/filtered_transport_costs_{year}.csv", year=TRANSPORT_YEARS)
    log:
        "logs/a_3a_unctad_filtering.log"
    shell:
        "pixi run python scripts/run_a3a_unctad_filtering.py > {log} 2>&1"


# ============================================================================
# STAGE A_3b: UNCTAD STEEL FILTERING (by year and HS chapter)
# ============================================================================

rule a_3b_unctad_steel_filtering:
    """
    Filter UNCTAD transport costs specifically for steel products by year and HS2 chapter.
    
    Input: Raw filtered UNCTAD transport data
    Output: Steel-specific transport costs by year and HS chapter
    """
    input:
        transport_data=ancient(UNCTAD_TRANSPORT + "/filtered_transport_costs_{year}.csv"),
        script="scripts/run_a3b_unctad_steel_filtering_by_year_hs.py",
        src="src/pre_processing/A_3b_UNCTAD_filtering_steel.py",
    params:
        year="{year}",
        hs_chapter="{hs}",
    resources:
        network_io=1,
    output:
        PD + "/A_3b_UNCTAD_trans_costs_fltrd/A_3b_UNCTAD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_3b_unctad_steel_filtering_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a3b_unctad_steel_filtering_by_year_hs.py {input.transport_data} {output} {params.year} {params.hs_chapter} > {log} 2>&1"


# ============================================================================
# STAGE A_3c: UNCTAD AGGREGATION (to Regional Level) - by year and HS chapter
# ============================================================================

rule a_3c_unctad_aggregation:
    """
    Aggregate steel transport costs from country-level to region-level by year and HS chapter.
    
    Input: Country-level steel transport costs for specific year/HS chapter
    Output: Regional aggregated transport costs
    """
    input:
        steel_transport=PD + "/A_3b_UNCTAD_trans_costs_fltrd/A_3b_UNCTAD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet",
        script="scripts/run_a3c_unctad_aggregation_by_year_hs.py",
        src=["src/pre_processing/A_3c_UNCTAD_aggregation.py", "src/utils.py"],
    params:
        year="{year}",
        hs_chapter="{hs}",
    output:
        PD + "/A_3c_UNCTAD_reg_trans_costs/A_3c_UNCTAD_regional_transport_costs_steel_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_3c_unctad_aggregation_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a3c_unctad_aggregation_by_year_hs.py {input.steel_transport} {output} {params.year} {params.hs_chapter} > {log} 2>&1"


# ============================================================================
# STAGE A_3a_OECD: OECD ITIC Bulk Filtering by HS codes
# ============================================================================

rule a_3a_oecd_filtering_bulk:
    """
    Filter massive OECD ITIC2026 bulk file to only HS codes defined in config.yaml.
    
    This preprocessing step significantly reduces the file size before year/chapter filtering.
    Input: OECD_ITIC2026_bulkfile.csv (raw OECD bulk data)
    Output: OECD transport costs filtered to config-defined HS codes
    """
    input:
        oecd_bulk=OECD_ITIC_BULK,
        script="scripts/run_a3a_oecd_filtering_bulk.py",
        src="src/pre_processing/A_3a_OECD_filtering_bulk.py",
    resources:
        network_io=1,
    output:
        PD + "/A_3a_OECD_bulk_fltrd/A_3a_OECD_filtered_hs_codes.parquet"
    log:
        "logs/a_3a_oecd_filtering_bulk.log"
    shell:
        "pixi run python scripts/run_a3a_oecd_filtering_bulk.py {input.oecd_bulk} {output} > {log} 2>&1"


# ============================================================================
# STAGE A_3b_OECD: OECD ITIC Steel Filtering (by year and HS chapter)
# ============================================================================

rule a_3b_oecd_steel_filtering:
    """
    Filter OECD ITIC2026 transport costs specifically for steel products by year and HS2 chapter.
    
    Input: Pre-filtered OECD data from A_3a (already filtered by HS codes)
    Output: Steel-specific transport costs by year and HS chapter
    """
    input:
        oecd_filtered=PD + "/A_3a_OECD_bulk_fltrd/A_3a_OECD_filtered_hs_codes.parquet",
        script="scripts/run_a3b_oecd_filtering_by_year_hs.py",
        src=["src/pre_processing/A_3b_OECD_filtering_steel.py", "src/utils.py"],
    params:
        year="{year}",
        hs_chapter="{hs}",
    output:
        PD + "/A_3b_OECD_trans_costs_fltrd/A_3b_OECD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_3b_oecd_steel_filtering_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a3b_oecd_filtering_by_year_hs.py {input.oecd_filtered} {output} {params.year} {params.hs_chapter} > {log} 2>&1"


# ============================================================================
# STAGE A_3c_OECD: OECD ITIC Aggregation (to Regional Level) - by year and HS chapter
# ============================================================================

rule a_3c_oecd_aggregation:
    """
    Aggregate OECD steel transport costs from country-level to region-level by year and HS chapter.
    
    Input: Country-level OECD steel transport costs for specific year/HS chapter
    Output: Regional aggregated transport costs
    """
    input:
        steel_transport=PD + "/A_3b_OECD_trans_costs_fltrd/A_3b_OECD_steel_transport_costs_filtered_iso3_HS{hs}_Y{year}.parquet",
        script="scripts/run_a3c_oecd_aggregation_by_year_hs.py",
        src="src/pre_processing/A_3c_OECD_aggregation.py",
    params:
        year="{year}",
        hs_chapter="{hs}",
    output:
        PD + "/A_3c_OECD_reg_trans_costs/A_3c_OECD_regional_transport_costs_steel_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_3c_oecd_aggregation_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a3c_oecd_aggregation_by_year_hs.py {input.steel_transport} {output} {params.year} {params.hs_chapter} > {log} 2>&1"


# ============================================================================
# STAGE A_3d: BACI-UNCTAD-OECD MERGE (by year and HS chapter)
# ============================================================================

rule a_3d_baci_unctad_merge:
    """
    Merge BACI trade data with both UNCTAD and OECD transport costs by year and HS chapter.
    This is the bottleneck that benefits most from year/HS splitting!
    
    Input: BACI trade with tariffs (A_2c, year/HS), ISO3 transport (mapped year/HS), regional transport (mapped year/HS)
    Output: Bilateral trade with transport costs from both sources (year/HS)
    
    Data integration strategy:
    - Keeps BOTH data sources if available (as separate columns)
    - Column names: OECD_transport_ad-valorem and Ad-valorem freight rate (UNCTAD)
    - OECD used for backfilling gaps if both available for same route
    - Downstream analysis can use either or both depending on needs
    
    For years without transport data (1995-2015, 2022-2024), uses year mapping from config.yaml:
    - 1995-2015 -> 2016 transport data
    - 2016-2021 -> actual year transport data
    - 2022-2024 -> 2021 transport data
    """
    input:
        baci_tariffs=PD + "/A_2c_BACI_trade_with_tariffs/A_2c_BACI_trade_with_tariffs_HS{hs}_Y{year}.parquet",
        transport_iso3_unctad=lambda wildcards: PD + f"/A_3b_UNCTAD_trans_costs_fltrd/A_3b_UNCTAD_steel_transport_costs_filtered_iso3_HS{wildcards.hs}_Y{get_transport_year(wildcards.year)}.parquet",
        transport_regional_unctad=lambda wildcards: PD + f"/A_3c_UNCTAD_reg_trans_costs/A_3c_UNCTAD_regional_transport_costs_steel_HS{wildcards.hs}_Y{get_transport_year(wildcards.year)}.parquet",
        transport_iso3_oecd=lambda wildcards: PD + f"/A_3b_OECD_trans_costs_fltrd/A_3b_OECD_steel_transport_costs_filtered_iso3_HS{wildcards.hs}_Y{wildcards.year}.parquet",
        transport_regional_oecd=lambda wildcards: PD + f"/A_3c_OECD_reg_trans_costs/A_3c_OECD_regional_transport_costs_steel_HS{wildcards.hs}_Y{wildcards.year}.parquet",
        script="scripts/run_a3d_baci_merge_by_year_hs.py",
        src=[
            "src/pre_processing/A_3d__BACI_transport_merge_processing.py",
            "src/pre_processing/A_3d1_manual_review_correction.py",
            "src/pre_processing/A_3d2_outlier_correction.py",
        ],
    params:
        year="{year}",
        hs_chapter="{hs}",
        transport_year=lambda wildcards: get_transport_year(wildcards.year),
    output:
        PD + "/A_3d_merged_trade/A_3d_merged_bilateral_trade_with_transport_costs_iso3_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_3d_baci_unctad_merge_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a3d_baci_merge_by_year_hs.py {input.baci_tariffs} {input.transport_iso3_unctad} {input.transport_regional_unctad} {input.transport_iso3_oecd} {input.transport_regional_oecd} {output} {params.year} {params.hs_chapter} {params.transport_year} > {log} 2>&1"


# ============================================================================
# STAGE A_3d2: OUTLIER DETECTION & CORRECTION (by HS chapter, all years together)
# ============================================================================

rule a_3d2_cross_country_correction:
    """
    PRODUCTION correction pass. Applies hand-curated, per-HS2-chapter manual-review
    overrides in-memory (data/processed_data/A_3d1_manually_reviewed/
    A_3d1_manual_reviewed_outliers_HS{hs}.csv), then the p_ratio_t/p_ratio_c
    dual-confirmation cross-country correction (src/pre_processing/
    A_3d2_cross_country_correction.py), on top of raw A_3d -- one combined pass, no
    intermediate manually-corrected directory is written.

    Unlike a_3d2_outlier_correction / a_3d2_percentile_gate above, this rule DOES feed
    a_3e_categorisation -- it is the sole production A_3d correction pass. The
    per-chapter manual-review CSV is a genuine rule input: editing it invalidates this
    HS chapter's entire downstream chain (a_3e_categorisation -> a_3f_regional_aggregation
    -> a_3e1/a_3f1_residual_outlier_scan).
    """
    input:
        merged=expand(
            PD + "/A_3d_merged_trade/A_3d_merged_bilateral_trade_with_transport_costs_iso3_HS{hs}_Y{year}.parquet",
            year=BACI_YEARS, allow_missing=True,
        ),
        review_csv=PD + "/A_3d1_manually_reviewed/A_3d1_manual_reviewed_outliers_HS{hs}.csv",
        script="scripts/run_a3d2_cross_country_correction.py",
        src=[
            "src/pre_processing/A_3d2_cross_country_correction.py",
            "src/pre_processing/cross_country_price_reference.py",
            "src/pre_processing/A_3d1_manual_review_correction.py",
            "src/pre_processing/A_3d2_outlier_correction.py",
        ],
    params:
        hs_chapter="{hs}",
        input_dir=PD + "/A_3d_merged_trade",
        output_dir=PD + "/A_3d2_cross_country_corrected_trade",
    output:
        corrected=expand(
            PD + "/A_3d2_cross_country_corrected_trade/A_3d2_cross_country_corrected_bilateral_trade_iso3_HS{hs}_Y{year}.parquet",
            year=BACI_YEARS, allow_missing=True,
        ),
        audit_log=PD + "/A_3d2_cross_country_corrected_trade/A_3d2_cross_country_audit_log_HS{hs}.parquet",
    log:
        "logs/a_3d2_cross_country_correction_HS{hs}.log"
    shell:
        "pixi run python scripts/run_a3d2_cross_country_correction.py {params.input_dir} {params.output_dir} {params.hs_chapter} {input.review_csv} > {log} 2>&1"


# ============================================================================
# STAGE A_3e: CATEGORISATION (by year and HS chapter)
# ============================================================================

rule a_3e_categorisation:
    """
    Categorize products based on HS codes by year and HS chapter.

    Input: A_3d2-corrected (manual overrides + automated cross-country correction)
    bilateral trade+transport data (year/HS) -- the production A_3d correction pass,
    see rule a_3d2_cross_country_correction.
    Output: Data with product category assignments (year/HS)
    """
    input:
        merged=PD + "/A_3d2_cross_country_corrected_trade/A_3d2_cross_country_corrected_bilateral_trade_iso3_HS{hs}_Y{year}.parquet",
        script="scripts/run_a3e_categorisation_by_year_hs.py",
        src=["src/pre_processing/A_3e_categorisation.py", "src/utils.py"],
    params:
        year="{year}",
        hs_chapter="{hs}",
    output:
        PD + "/A_3e_categorised_trade/A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs}_Y{year}.parquet"
    log:
        "logs/a_3e_categorisation_HS{hs}_Y{year}.log"
    shell:
        "pixi run python scripts/run_a3e_categorisation_by_year_hs.py {input.merged} {output} {params.year} {params.hs_chapter} > {log} 2>&1"


# ============================================================================
# STAGE A_3f: REGIONAL AGGREGATION (combine all year/HS files)
# ============================================================================

rule a_3f_regional_aggregation:
    """
    Aggregate all year/HS chapter categorized trade data to regional level.
    This rule combines all 90 year/HS files into a single final output per region type.
    
    Now parameterized to support multiple region types (REMIND, ATLAS, etc.) from config.yaml.
    Each region type produces a separate output file with the region_type suffix.
    
    Input: All categorized bilateral trade data files (90 files: 30 years × 3 HS chapters)
    Output: Regional aggregated trade data for model inputs (one file per region type)
    """
    input:
        categorized=expand(PD + "/A_3e_categorised_trade/A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs}_Y{year}.parquet",
                          year=BACI_YEARS, hs=HS_CHAPTERS),
        script="scripts/run_a3f_regional_aggregation_combined.py",
        src=["src/pre_processing/A_3f_regional_aggregation.py", "src/utils.py"],
    params:
        region_type="{region_type}",
    output:
        regional=MI + "/A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet",
        regional_ext=EXT_MI + "/A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet",
    log:
        "logs/a_3f_regional_aggregation_{region_type}.log"
    shell:
        "pixi run python scripts/run_a3f_regional_aggregation_combined.py {output.regional} {output.regional_ext} {params.region_type} > {log} 2>&1"


# ============================================================================
# STAGE A_3h: EXPORT PRODUCT-MIX INDEX (per region type)
# ============================================================================

rule a_3h_export_mix_index:
    """
    Split each exporter region's export unit value into a product-mix effect and a
    within-product price effect at HS6 level (shift-share + exporter/HS6/importer
    fixed-effects regression), for the model's HS72_core scope, from the corrected
    A_3d2 iso3 x HS6 flows (same input as A_3e, so consistent with A_3f).

    Input: A_3d2 files for config export_mix_index.hs_chapters, all BACI years
    Output: one row per (year, exporter region), one file per region type
    """
    input:
        corrected=expand(
            PD + "/A_3d2_cross_country_corrected_trade/A_3d2_cross_country_corrected_bilateral_trade_iso3_HS{hs}_Y{year}.parquet",
            year=BACI_YEARS, hs=config["export_mix_index"]["hs_chapters"],
        ),
        script="scripts/run_a3h_export_mix_index.py",
        src=["src/pre_processing/A_3h_export_mix_index.py", "src/utils.py"],
    params:
        input_dir=PD + "/A_3d2_cross_country_corrected_trade",
        region_type="{region_type}",
    output:
        mix=MI + "/A_3h_export_mix_index_{region_type}.parquet",
        mix_ext=EXT + "/data/model_inputs/A_3h_export_mix_index_{region_type}.parquet",
    log:
        "logs/a_3h_export_mix_index_{region_type}.log"
    shell:
        "pixi run python scripts/run_a3h_export_mix_index.py {params.input_dir} {output.mix} {output.mix_ext} {params.region_type} > {log} 2>&1"


# ============================================================================
# STAGE A_3e1 / A_3f1: RESIDUAL-OUTLIER SCAN (side report, after A_3d2/A_3e correction)
# ============================================================================

rule a_3e1_residual_outlier_scan:
    """
    Side report only: scans production A_3e (now built from A_3d2-corrected data) for
    rows STILL exceeding p_ratio_t>100 AND p_ratio_c>100 AND v_raw>500kUSD AND
    q_raw>1000 tonnes (ALL FOUR required, see config.yaml's residual_outlier_scan_A3e
    section). Never modifies A_3e_categorised_trade/.
    """
    input:
        categorised=expand(
            PD + "/A_3e_categorised_trade/A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS{hs}_Y{year}.parquet",
            year=BACI_YEARS, allow_missing=True,
        ),
        script="scripts/run_a3e1_residual_outlier_scan.py",
        src=[
            "src/pre_processing/A_3e1_residual_outlier_scan.py",
            "src/pre_processing/A_3e2_cross_country_correction.py",
            "src/pre_processing/cross_country_price_reference.py",
            "src/pre_processing/A_3e2_outlier_correction.py",
        ],
    params:
        hs_chapter="{hs}",
        input_dir=PD + "/A_3e_categorised_trade",
        output_dir=PD + "/A_3e1_residual_outliers",
    output:
        flagged=PD + "/A_3e1_residual_outliers/A_3e1_residual_outliers_HS{hs}.parquet",
    log:
        "logs/a_3e1_residual_outlier_scan_HS{hs}.log"
    shell:
        "pixi run python scripts/run_a3e1_residual_outlier_scan.py {params.input_dir} {params.output_dir} {params.hs_chapter} > {log} 2>&1"


rule a_3f1_residual_outlier_scan:
    """
    Side report only: scans production A_3f (per region_type, transitively rebuilt from
    corrected A_3d2 data) for cells STILL exceeding p_ratio_t>100 AND p_ratio_c>100 AND
    v_raw>500kUSD AND q_raw>1000 tonnes (see config.yaml's residual_outlier_scan_A3f
    section). Never modifies data/model_inputs/.
    """
    input:
        regional=MI + "/A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet",
        script="scripts/run_a3f1_residual_outlier_scan.py",
        src=[
            "src/pre_processing/A_3f1_residual_outlier_scan.py",
            "src/pre_processing/A_3f_regional_aggregation.py",
            "src/utils.py",
            "src/pre_processing/cross_country_price_reference.py",
            "src/pre_processing/A_3f_outlier_scan.py",
        ],
    params:
        model_inputs_dir=MI,
        region_type="{region_type}",
    output:
        flagged=PD + "/A_3f1_residual_outliers/A_3f1_residual_outliers_{region_type}.parquet",
    log:
        "logs/a_3f1_residual_outlier_scan_{region_type}.log"
    shell:
        "pixi run python scripts/run_a3f1_residual_outlier_scan.py {params.model_inputs_dir} {output.flagged} {params.region_type} > {log} 2>&1"


# ============================================================================
# STAGE A_4: WORLDSTEEL PRODUCTION DATA (Two-step: ISO3 processing + regional aggregation)
# ============================================================================


rule a_4_worldsteel_iso3_by_category:
    """
    Process WorldSteel production data for a single category (parallel by category).
    
    Step A_4a: Process each product category's Excel file independently
    Input: {category}_2023-10-23.xlsx, Combined REMIND+ATLAS region mapping
    Output: ISO3-level parquet with country-level detail and regional mappings
    
    Processes:
    - Read Excel file for specific category
    - Melt years to long format
    - Map countries to ISO3 codes and regions
    - Includes additional region columns from config.yaml (e.g., ATLAS_CODE)
    - Output ISO3-level data with all region mappings
    """
    input:
        excel=WORLDSTEEL + "/{category}_2023-10-23.xlsx",
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        script="scripts/run_a4_worldsteel_iso3_by_category.py",
        src=["src/pre_processing/A_4_WorldSteel_Steel_Production_data_processing.py", "src/utils.py"],
    params:
        category="{category}",
        start_year=config["years"]["start"],
    resources:
        network_io=1,
    output:
        iso3=PD + "/A_4_steel_production_iso3/A_4_steel_production_iso3_{category}.parquet"
    log:
        "logs/a_4_worldsteel_iso3_{category}.log"
    shell:
        "pixi run python scripts/run_a4_worldsteel_iso3_by_category.py {input.excel} {input.region_map} {output.iso3} {params.category} {params.start_year} > {log} 2>&1"


rule a_4_worldsteel_regional_aggregation:
    """
    Aggregate all WorldSteel product categories to regional level for a specific region type.
    
    Step A_4b: Combine all ISO3-level category files and aggregate to regions
    Input: All ISO3-level parquet files from A_4a (one per category)
    Output: Regional-level parquet with aggregated quantities for specified region type
    
    Processes:
    - Load all ISO3 files
    - Combine into one dataset
    - Aggregate by (Year, region_column, category) where region_column depends on region_type
      - REMIND: RegionCode
      - ATLAS: ATLAS_CODE
    - Output separate file for each region type
    
    Parameterized over region_types from config.yaml.
    """
    input:
        iso3_files=expand(
            PD + "/A_4_steel_production_iso3/A_4_steel_production_iso3_{category}.parquet",
            category=WS_PRODUCT_CATEGORIES
        ),
        script="scripts/run_a4_worldsteel_regional_aggregation.py",
        src=["src/pre_processing/A_4_WorldSteel_Steel_Production_data_processing.py", "src/utils.py"],
    params:
        region_type="{region_type}",
    output:
        regional=MI + "/A_4_steel_production_categorised_region_{region_type}.parquet",
        regional_ext=EXT_MI + "/A_4_steel_production_categorised_region_{region_type}.parquet",
    log:
        "logs/a_4_worldsteel_regional_aggregation_{region_type}.log"
    shell:
        "pixi run python scripts/run_a4_worldsteel_regional_aggregation.py {output.regional} {output.regional_ext} {input.iso3_files} {params.region_type} > {log} 2>&1"


# ============================================================================
# STAGE A_5: REMIND STEEL DEMAND DATA (Two-step: scenario processing + regional aggregation)
# ============================================================================


rule a_5a_remind_shares:
    """
    Process individual REMIND MIF scenario files to extract steel production shares.
    
    Step A_5a: Process each scenario MIF file -> parquet files (parallel by scenario)
    
    Input: REMIND MIF CSV file for a specific scenario
    Output: Parquet file with steel production data and shares (DRI, SCRAP, BF-BOF)
    """
    input:
        mif_file=lambda wildcards: f"{REMIND_INPUT_DIR}/REMIND_generic_SSP2-{wildcards.scenario}-AMT.mif",
        script="scripts/run_a5a_remind_shares.py",
        src="src/pre_processing/A_5a_REMIND_shares_processing.py",
    params:
        scenario="{scenario}",
    resources:
        network_io=1,
    output:
        PD + "/A_5a_REMIND_steel_data/A_5a_steel_data_{scenario}.parquet"
    log:
        "logs/a_5a_remind_shares_{scenario}.log"
    shell:
        "pixi run python scripts/run_a5a_remind_shares.py {input.mif_file} {output} {params.scenario} > {log} 2>&1"


rule a_5b_remind_regional_aggregation:
    """
    Combine all REMIND scenario parquet files into a single consolidated regional table.
    
    Step A_5b: Combine scenario files -> consolidated parquet for model inputs
    
    Input: All scenario parquet files from A_5a
    Output: Consolidated regional table with all scenarios combined
    """
    input:
        scenario_files=expand(
            PD + "/A_5a_REMIND_steel_data/A_5a_steel_data_{scenario}.parquet",
            scenario=REMIND_SCENARIOS
        ),
        script="scripts/run_a5b_remind_regional_aggregation.py",
        src=["src/pre_processing/A_5b_REMIND_regional_aggregation.py", "src/utils.py"],
    output:
        regional=MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
        regional_ext=EXT_MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
    log:
        "logs/a_5b_remind_regional_aggregation.log"
    shell:
        "pixi run python scripts/run_a5b_remind_regional_aggregation.py {output.regional} {output.regional_ext} {input.scenario_files} > {log} 2>&1"


rule a_5b_atlas_regional_aggregation:
    """
    Build the ATLAS-region production/technology-share table by downscaling
    REMIND regional production (A_5b REMIND) using ISO3-level MFA
    fabrication-demand shares (A_6) as weights.

    Computes weights at ISO3 granularity against each country's TRUE REMIND
    region (via A_6's 'region'/'region_atlas' columns, already joined against
    the authoritative Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv) --
    required because 4 of 27 ATLAS regions straddle two REMIND regions (e.g.
    NEU is majority UK, a REMIND-EUR country; OZE is majority Australia/NZ, a
    REMIND-CAZ pair, plus REMIND-OAS Pacific islands). This replaces the
    previous pragmatic 1:1 broadcast mirror (atlas_region_mirror.mapping in
    config.yaml), which is still used by a_7_atlas_mirror.
    """
    input:
        remind_file=MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
        mfa_file= MI + "/A_6_MFA_fabrication_data.parquet",
        script="scripts/run_a5b_atlas_regional_aggregation.py",
        src="src/pre_processing/A_5b_ATLAS_regional_aggregation.py",
    output:
        regional=MI + "/A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet",
        regional_ext=EXT_MI + "/A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet",
        iso3= PD + "/A_5b_ATLAS_regional_dri_share_and_steel_demand_iso3.parquet",
    log:
        "logs/a_5b_atlas_regional_aggregation.log"
    shell:
        "pixi run python scripts/run_a5b_atlas_regional_aggregation.py {input.remind_file} {input.mfa_file} {output.regional} {output.regional_ext} {output.iso3} > {log} 2>&1"


rule a_5e_gem_units:
    """
    GEM Global Iron and Steel Tracker: unit-level steel-making capacity table (capacity, start year,
    removal year) from the raw steel-unit and plant-level workbooks, plus a log of dropped /
    fallback / undated units.
    """
    input:
        steel_unit_file=GEM_STEEL_UNIT_FILE,
        plant_file=GEM_PLANT_FILE,
        script="scripts/run_a5e_gem_units.py",
        src=["src/pre_processing/A_5e_GEM_steel_capacity.py", "src/utils.py"],
    output:
        units=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_units.parquet",
        log_table=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_units_log.parquet",
    log:
        "logs/a_5e_gem_units.log"
    shell:
        "pixi run python scripts/run_a5e_gem_units.py {input.steel_unit_file} {input.plant_file} {output.units} {output.log_table} > {log} 2>&1"


rule a_5e_gem_capacity_iso3:
    """
    Year-end GEM capacity stock per country and technology (BOF, EAF_IF, combined), 1990-2025.
    """
    input:
        units=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_units.parquet",
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        script="scripts/run_a5e_gem_capacity_iso3.py",
        src=["src/pre_processing/A_5e_GEM_steel_capacity.py", "src/utils.py"],
    output:
        iso3=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_iso3.parquet",
    log:
        "logs/a_5e_gem_capacity_iso3.log"
    shell:
        "pixi run python scripts/run_a5e_gem_capacity_iso3.py {input.units} {input.region_map} {output.iso3} > {log} 2>&1"


rule a_5e_gem_capacity_regional:
    """
    Aggregate the GEM capacity stock to one region type; yearly and rolling 5-year growth tables.
    """
    input:
        iso3=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_iso3.parquet",
        script="scripts/run_a5e_gem_capacity_regional.py",
        src=["src/pre_processing/A_5e_GEM_steel_capacity.py", "src/pre_processing/A_5_capacity_growth_utils.py"],
    params:
        region_type="{region_type}",
    output:
        levels=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_{region_type}.parquet",
        yearly=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_yearly_growth_{region_type}.parquet",
        rolling=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_rolling5y_growth_{region_type}.parquet",
    log:
        "logs/a_5e_gem_capacity_regional_{region_type}.log"
    shell:
        "pixi run python scripts/run_a5e_gem_capacity_regional.py {input.iso3} {output.levels} {output.yearly} {output.rolling} {params.region_type} > {log} 2>&1"


rule a_5c_income_cagr_bounds:
    """
    Rolling 5-year GEM steelmaking-CAPACITY growth (combined, BOF, EAF+IF) per REMIND-12 region,
    classified into World Bank income bands from REMIND's own GDP-per-capita trajectory at each
    window's base year (f_gdp.cs3r x st_population.cs4r), and per-technology / per-band empirical
    min/max bounds, which a_5d uses to cap REMIND's future trajectories. OECD capacity can be added
    for comparison outside the pipeline: helper/A_5_OECD/run_oecd_capacity.py --with-bounds.
    """
    input:
        gem_rolling=PD + "/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_rolling5y_growth_REMIND.parquet",
        gdp_file=REMIND_MR_DRIVERS_DIR + "/f_gdp.cs3r",
        population_file=REMIND_MR_DRIVERS_DIR + "/st_population.cs4r",
        script="scripts/run_a5c_income_cagr_bounds.py",
        src=["src/pre_processing/A_5c_historical_income_cagr_bounds.py", "src/pre_processing/A_5_income_cagr_utils.py"],
    output:
        history=PD + "/A_5c_historical_income_cagr_bounds/A_5c_capacity_cagr_history.parquet",
        bounds=PD + "/A_5c_historical_income_cagr_bounds/A_5c_income_cagr_bounds.parquet",
    log:
        "logs/a_5c_income_cagr_bounds.log"
    shell:
        "pixi run python scripts/run_a5c_income_cagr_bounds.py {input.gem_rolling} {input.gdp_file} {input.population_file} {output.history} {output.bounds} > {log} 2>&1"


rule a_5d_remind_income_capped_trajectory:
    """
    Cap REMIND's future non-DRI (combined), BF_BOF (fossil_unabated) and SCRAP_EAF (scrap_eaf)
    trajectories (A_5b REMIND) against the historical income-group GEM capacity-growth bounds from
    A_5c (combined / BOF / EAF+IF), so A_11d's supply-curve stretching isn't driven by
    growth/decline rates far more extreme than anything ever actually observed for a region at
    that income level. Afterwards SCRAP_EAF is additionally capped at REMIND-MFA available scrap
    (A_6d REMIND value_mt = BOF + EAF scrap) for years >= income_cagr_cap.scrap_availability_cap.from_year.
    Schema-identical drop-in replacement for A_5b_REMIND's model_inputs output.
    """
    input:
        remind_file=MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
        available_scrap_file=PD + "/A_6d_REMIND-MFA_available_scrap/A_6d_REMIND-MFA_available_scrap_REMIND.parquet",
        bounds_file=PD + "/A_5c_historical_income_cagr_bounds/A_5c_income_cagr_bounds.parquet",
        gdp_file=REMIND_MR_DRIVERS_DIR + "/f_gdp.cs3r",
        population_file=REMIND_MR_DRIVERS_DIR + "/st_population.cs4r",
        script="scripts/run_a5d_remind_income_capped_trajectory.py",
        src=["src/pre_processing/A_5d_REMIND_income_capped_trajectory.py", "src/pre_processing/A_5_income_cagr_utils.py"],
    output:
        regional=MI + "/A_5d_REMIND_income_capped_dri_share_and_steel_demand.parquet",
        regional_ext=EXT + "/data/model_inputs/A_5d_REMIND_income_capped_dri_share_and_steel_demand.parquet",
        trace=PD + "/A_5d_REMIND_income_capped_trajectory/A_5d_capping_trace.parquet",
        scrap_trace=PD + "/A_5d_REMIND_income_capped_trajectory/A_5d_scrap_availability_cap_trace.parquet",
    log:
        "logs/a_5d_remind_income_capped_trajectory.log"
    shell:
        "pixi run python scripts/run_a5d_remind_income_capped_trajectory.py {input.remind_file} {input.bounds_file} {input.gdp_file} {input.population_file} {output.regional} {output.regional_ext} {output.trace} {input.available_scrap_file} {output.scrap_trace} > {log} 2>&1"


rule a_5d_atlas_income_capped_trajectory:
    """
    ATLAS-level income-capped trajectory: reuses a_5b_atlas_regional_aggregation's
    aggregate_atlas_production() unmodified, pointed at a_5d's REMIND-level capped
    output instead of the raw A_5b REMIND file. Same ISO3-level MFA-weighted
    downscaling, same schema as A_5b_ATLAS's output.
    """
    input:
        remind_file=MI + "/A_5d_REMIND_income_capped_dri_share_and_steel_demand.parquet",
        mfa_file=MI + "/A_6_MFA_fabrication_data.parquet",
        script="scripts/run_a5b_atlas_regional_aggregation.py",
        src="src/pre_processing/A_5b_ATLAS_regional_aggregation.py",
    output:
        regional=MI + "/A_5d_ATLAS_income_capped_dri_share_and_steel_demand.parquet",
        regional_ext=EXT + "/data/model_inputs/A_5d_ATLAS_income_capped_dri_share_and_steel_demand.parquet",
        iso3=PD + "/A_5d_ATLAS_income_capped_dri_share_and_steel_demand_iso3.parquet",
    log:
        "logs/a_5d_atlas_income_capped_trajectory.log"
    shell:
        "pixi run python scripts/run_a5b_atlas_regional_aggregation.py {input.remind_file} {input.mfa_file} {output.regional} {output.regional_ext} {output.iso3} > {log} 2>&1"


# ============================================================================
# STAGE A_6: MFA FABRICATION DATA
# ============================================================================


rule a_6_mfa_fabrication:
    """
    Process MFA fabrication market data and convert units from t to Mt.

    With steel_mfa.region_resolution 'iso3', the input gets REMIND/ATLAS region columns
    from the region mapping. With 'H12', the input is already at REMIND region resolution;
    the region mapping is then only used to check that its regions are REMIND regions
    (so ISO3 data run with the H12 setting fails instead of passing through silently).

    Input: Fabrication CSV file, region mapping
    Output: Parquet file with fabrication data in Mt units with regional mappings
    """
    input:
        fabrication_file=MFA_STEEL_INPUT_FILE,
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        script="scripts/run_a6_mfa_fabrication.py",
        src=["src/pre_processing/A_6_MFA_fabrication_processing.py", "src/utils.py"],
    params:
        region_col="RegionCode",
        region_resolution=STEEL_MFA_REGION_RESOLUTION,
    resources:
        network_io=1,
    output:
        local=MI + "/A_6_MFA_fabrication_data.parquet",
        external=EXT_MI + "/A_6_MFA_fabrication_data.parquet",
    log:
        "logs/a_6_mfa_fabrication.log"
    shell:
        "pixi run python scripts/run_a6_mfa_fabrication.py {input.fabrication_file} {input.region_map} {output.local} {output.external} {params.region_col} {params.region_resolution} > {log} 2>&1"


# ============================================================================
# STAGE A_6b: MFA FABRICATION REGIONAL AGGREGATION (per region type)
# ============================================================================

rule a_6b_mfa_fabrication_regional_aggregation:
    """
    Aggregate MFA fabrication ISO3-level data to regional level for a specific region type.
    
    Step A_6b: Aggregate the ISO3-level MFA data (from A_6) to regional level
    Input: ISO3-level MFA fabrication data with region mappings
    Output: Regional-level parquet with fabrication quantities per region type
    
    Processes:
    - Load ISO3-level MFA data (which already has region and region_atlas columns)
    - Aggregate by (Time, region_column) where region_column depends on region_type
      - REMIND: uses "region" column (from RegionCode)
      - ATLAS: uses "region_atlas" column (from ATLAS_CODE)
    - Output separate file for each region type
    
    Parameterized over region_types from config.yaml.
    """
    input:
        iso3_file=MI + "/A_6_MFA_fabrication_data.parquet",
        script="scripts/run_a6b_mfa_fabrication_regional_aggregation.py",
        src=["src/pre_processing/A_6b_MFA_fabrication_regional_aggregation.py", "src/utils.py"],
    params:
        region_type="{region_type}",
    output:
        regional=MI + "/A_6b_MFA_fabrication_data_{region_type}.parquet",
        regional_ext=EXT_MI + "/A_6b_MFA_fabrication_data_{region_type}.parquet",
    log:
        "logs/a_6b_mfa_fabrication_regional_{region_type}.log"
    shell:
        "pixi run python scripts/run_a6b_mfa_fabrication_regional_aggregation.py {input.iso3_file} {output.regional} {output.regional_ext} {params.region_type} > {log} 2>&1"


# ============================================================================
# STAGE A_6d: REMIND-MFA AVAILABLE SCRAP
# ============================================================================

rule a_6d_remind_mfa_available_scrap:
    """
    Available steel scrap for steelmaking from REMIND-MFA.

    value_mt = scrap_pool__steel_production_scrap_based per (Time, ISO3) (all scrap
    used in steelmaking: end-of-life scrap after trade + forming/manufacturing scrap),
    converted t -> Mt and aggregated to REMIND (RegionCode) and ATLAS (ATLAS_CODE) regions.
    scrap_pool__excess_scrap (not used in production), eol_management__scrap_market
    (EOL scrap before trade, per End Use) and scrap_market__scrap_pool (EOL scrap after
    trade) are carried along as comparison columns (excess_scrap_mt,
    eol_scrap_pre_trade_*_mt, eol_scrap_post_trade_mt), not summed into value_mt.

    With steel_mfa.region_resolution 'H12', the inputs are already at REMIND region
    resolution; the region mapping is then only used to check that their regions are
    REMIND regions, and only the REMIND table is written (no ISO3 / ATLAS table).

    Output: ISO3 table (Time, Region, region, region_atlas, <component>_mt, value_mt)
            and one regional table per region type (Time, region, <component>_mt, value_mt)
    """
    input:
        production_file=MFA_SCRAP_PRODUCTION_FILE,
        excess_file=MFA_SCRAP_EXCESS_FILE,
        eol_pre_trade_file=MFA_EOL_SCRAP_PRE_TRADE_FILE,
        eol_post_trade_file=MFA_EOL_SCRAP_POST_TRADE_FILE,
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        script="scripts/run_a6d_remind_mfa_available_scrap.py",
        src=["src/pre_processing/A_6d_REMIND_MFA_available_scrap.py", "src/utils.py"],
    params:
        region_resolution=STEEL_MFA_REGION_RESOLUTION,
    resources:
        network_io=1,
    output:
        **A_6D_OUTPUTS,
    log:
        "logs/a_6d_remind_mfa_available_scrap.log"
    shell:
        "pixi run python scripts/run_a6d_remind_mfa_available_scrap.py {input.production_file} {input.excess_file} {input.eol_pre_trade_file} {input.eol_post_trade_file} {input.region_map} --region-resolution {params.region_resolution} "
        + A_6D_OUTPUT_FLAGS + " > {log} 2>&1"


# ============================================================================
# STAGES A_4c / A_6c: PLASTICS REMIND-MFA INGEST
# ============================================================================
# Both remind-mfa plastics CSVs are already at REMIND-H12 region resolution, so
# there is no ISO3 mapping or regional aggregation stage (and no ATLAS variant).
# Material scope (polymers + rubbers, no textile fibres) comes from
# config.yaml plastics_mfa.exclude_materials.

rule a_4c_plastics_production:
    """
    Ingest remind-mfa plastics production (historic years used for calibration).

    Input: production_by_region_year.csv (Time, Region, Material, value [t])
    Output: Parquet mirroring the A_4 schema (Year, region, category, quantity [kt])
            with category='primary_plastics'
    """
    input:
        production_file=PLASTICS_PROD_FILE,
    resources:
        network_io=1,
    output:
        local=MI + "/A_4c_plastics_production_REMIND.parquet",
        external=EXT_MI + "/A_4c_plastics_production_REMIND.parquet",
    log:
        "logs/a_4c_plastics_production.log"
    shell:
        "pixi run python scripts/run_plastics_remind_mfa.py production {input.production_file} {output.local} {output.external} > {log} 2>&1"


rule a_6c_plastics_fabrication:
    """
    Ingest remind-mfa plastics fabrication demand.

    Input: primary_market__fabrication.csv (Time, Element, Region, Material, value [t])
    Output: Parquet mirroring the A_6b schema (Time, region, value_mt [Mt])
    """
    input:
        fabrication_file=PLASTICS_FAB_FILE,
    resources:
        network_io=1,
    output:
        local=MI + "/A_6c_plastics_fabrication_data_REMIND.parquet",
        external=EXT_MI + "/A_6c_plastics_fabrication_data_REMIND.parquet",
    log:
        "logs/a_6c_plastics_fabrication.log"
    shell:
        "pixi run python scripts/run_plastics_remind_mfa.py fabrication {input.fabrication_file} {output.local} {output.external} > {log} 2>&1"


# ============================================================================
# STAGE A_7: CBAM CO2 INTENSITY AND REMIND SHARES MERGE
# ============================================================================

rule a_7_cbam_processing:
    """
    Merge CBAM CO2 intensity data with REMIND share data.
    
    Input: 
        - CBAM CO2 intensity CSV file (time-invariant, per region)
        - REMIND share data parquet from A_5b (time-variant, per region/year/scenario)
    Output: 
        Merged parquet file with tidy format containing:
        - REGION, Year, Scenario
        - CO2 intensity columns for each technology (SCRAP-EAF, DRI-EAF, BF-BOF, default)
        - Share columns (DRI_Share, SCRAP_Share, BF_BOF_Share)
        - Derived columns: SCRAP_BOF_Share, SCRAP_new_Share, BF_BOF_new_Share
        - Weighted_CO2_intensity (weighted average of SCRAP-EAF and BF-BOF)
    
    The merge creates one row per REGION, Year, Scenario combination.
    CBAM data (time-invariant) is repeated for each year and scenario.
    """
    input:
        cbam_file=CBAM_CO2,
        remind_file=MI + "/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet",
        script="scripts/run_a7_cbam.py",
        src=["src/pre_processing/A_7_CBAM_processing.py", "src/utils.py"],
    resources:
        network_io=1,
    output:
        regional=MI + "/A_7_CBAM_merged.parquet",
        regional_ext=EXT_MI + "/A_7_CBAM_merged.parquet",
    log:
        "logs/a_7_cbam_processing.log"
    shell:
        "pixi run python scripts/run_a7_cbam.py {input.cbam_file} {input.remind_file} {output.regional} {output.regional_ext} > {log} 2>&1"


rule a_7_atlas_mirror:
    """
    Build a mirrored ATLAS-region output from the A_7 REMIND-level merged table.

    Pragmatic ATLAS region expansion: broadcasts each REMIND region's full row
    (CO2 intensities, shares, weighted intensity) to its child ATLAS regions
    using the hardcoded mapping in config.yaml (atlas_region_mirror.mapping).
    """
    input:
        remind_file=MI + "/A_7_CBAM_merged.parquet",
        script="scripts/run_a7_atlas_mirror.py",
        src=["src/pre_processing/A_7_CBAM_processing.py", "src/utils.py"],
    output:
        regional=MI + "/A_7_CBAM_merged_ATLAS.parquet",
        regional_ext=EXT_MI + "/A_7_CBAM_merged_ATLAS.parquet",
    log:
        "logs/a_7_atlas_mirror.log"
    shell:
        "pixi run python scripts/run_a7_atlas_mirror.py {input.remind_file} {output.regional} {output.regional_ext} > {log} 2>&1"


# ============================================================================
# STAGE A_8: EU ETS PRICE PROJECTIONS
# ============================================================================

rule a_8_ets_price_projections:
    """
    Process EU ETS price projections and CBAM factor data from Excel to parquet format.
    
    Input:
        - EU-ETS-price_projections.xlsx (from the CBAM_DATA root; see config/paths.py)
        - free-allocations-cbam-factor.xlsx (from the CBAM_DATA root; see config/paths.py)
        - Region mapping CSV (from A_1)
    Output: 
        Parquet file with structure: Region, year, Bound, CO2_price, cbam_factor
        
    Processing:
        - Filters to year range 2023-2050 (from config.yaml)
        - Maps regions to REMIND region codes
        - Averages multiple CO2-price values for same region/year/bound triplet
        - CBAM factor is the same for all bounds (repeated for each bound)
        - Ensures all REMIND regions are included (with empty cells if no data)
        - Regions not in REMIND mapping are excluded
    """
    input:
        ets_file=ETS_PRICE_FILE,
        cbam_factor_file=ETS_CBAM_FACTOR_FILE,
        region_map=PD + "/Remind_H12_unm49_iso3_region_mapping.csv",
        script="scripts/run_a8_eu_ets.py",
        src="src/pre_processing/A_8_EU_ETS_processing.py",
    resources:
        network_io=1,
    output:
        regional=MI + "/A_8_EU_ETS_price_projections.parquet",
        regional_ext=EXT_MI + "/A_8_EU_ETS_price_projections.parquet",
    log:
        "logs/a_8_ets_price_projections.log"
    shell:
        "pixi run python scripts/run_a8_eu_ets.py {input.ets_file} {input.region_map} {input.cbam_factor_file} {output.regional} {output.regional_ext} > {log} 2>&1"


# ============================================================================
# STAGE A_9: GSCT SUPPLY CURVES
# ============================================================================

rule a_9a_create_gsct_csv:
    """
    Create GSCT steel supply curves CSV from Excel using combined REMIND+ATLAS region mapping.
    Outputs CSV with both remind_region and ATLAS_CODE columns.
    """
    input:
        excel=GSCT_INPUT_EXCEL,
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        script="scripts/run_a9a_create_gsct_csv.py",
        src=["src/pre_processing/A_9a_create_gsct_csv.py", "src/utils.py"],
    resources:
        network_io=1,
    output:
        csv=PD + "/A_9a_gsct/gsct_grey_steel_supply_curves.csv",
        csv_ext=EXT + "/data/processed_data/A_9a_gsct/gsct_grey_steel_supply_curves.csv",
    log:
        "logs/a_9a_create_gsct_csv.log"
    shell:
        "pixi run python scripts/run_a9a_create_gsct_csv.py {input.excel} {input.region_map} {output.csv} {output.csv_ext} > {log} 2>&1"


rule a_9b_gsct_supply_curves:
    """
    Process GSCT supply curves anchored to WorldSteel production data.
    Parameterized by region_type (REMIND or ATLAS).
    Uses Approach B: loads config.yaml directly in the script.
    """
    input:
        gsct_csv=PD + "/A_9a_gsct/gsct_grey_steel_supply_curves.csv",
        worldsteel=lambda wildcards: MI + f"/A_4_steel_production_categorised_region_{wildcards.region_type}.parquet",
        script="scripts/run_a9b_gsct_supply_curves.py",
        src="src/pre_processing/A_9b_gsct_supply_curves.py",
    params:
        region_type="{region_type}",
    output:
        points=PD + "/A_9a_gsct/A_9b_gsct_supply_curve_points_{region_type}.parquet",
        params=MI + "/A_9b_gsct_supply_curve_params_{region_type}.parquet",
        params_ext=EXT_MI + "/A_9b_gsct_supply_curve_params_{region_type}.parquet",
    log:
        "logs/a_9b_gsct_supply_curves_{region_type}.log"
    shell:
        "pixi run python scripts/run_a9b_gsct_supply_curves.py {input.gsct_csv} {input.worldsteel} {output.points} {output.params} {output.params_ext} --region-type {params.region_type} > {log} 2>&1"


rule a_9c_gsct_supply_curves_plots:
    """
    Generate GSCT supply curve PDF plots by region.
    Parameterized by region_type.
    """
    input:
        points=PD + "/A_9a_gsct/A_9b_gsct_supply_curve_points_{region_type}.parquet",
        params=MI + "/A_9b_gsct_supply_curve_params_{region_type}.parquet",
        script="scripts/run_a9c_gsct_supply_curves_plots.py",
        src="src/pre_processing/A_9c_gsct_supply_curves_plots.py",
    params:
        region_type="{region_type}",
    output:
        pdf=VIS + "/A_9a_gsct/A_9c_gsct_supply_curves_{region_type}_plots.pdf",
    log:
        "logs/a_9c_gsct_plots_{region_type}.log"
    shell:
        "pixi run python scripts/run_a9c_gsct_supply_curves_plots.py {input.points} {input.params} {output.pdf} --region-type {params.region_type} > {log} 2>&1"


# ============================================================================
# STAGE A_10a: TRACE SUPPLY CURVES (unified REMIND + ATLAS workflow)
# ============================================================================

rule a_10a_process_trace_supply:
    """
    Process TRACE marginal-cost CSV files into tidy, aggregated, and fit parquet tables.
    Unified REMIND + ATLAS workflow (parameterized by region_type): both now share the same TRACE
    export format (<region_code>_marginal_cost_<product>.csv, one file per target region), so a
    single script/rule handles both, mirroring the a_11a_merge_steel_iq_supply_curves pattern.

    Processes ALL available year folders found under the TRACE input directory.
    Uses Approach B: loads config.yaml directly in the script.
    """
    input:
        region_map=PD + "/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.csv",
        # Directory dependency only (its own mtime, i.e. subfolders added/removed directly under
        # it, e.g. a new 2035/) - not a deep glob. Good enough to trigger a rerun when a new year
        # is dropped in; editing files inside an existing year folder won't be detected.
        region_dir=lambda wildcards: f"{TRACE_INPUT_DIR}/{wildcards.region_type}",
        script="scripts/run_a10a_process_trace_supply.py",
        src="src/pre_processing/A_10a_trace_supply_curves.py",
    params:
        input_dir=TRACE_INPUT_DIR,
        region_type="{region_type}",
    resources:
        network_io=1,
    output:
        tidy=PD + "/A_10_trace/A_10a_trace_supply_curves_tidy_{region_type}.parquet",
        aggregated=PD + "/A_10_trace/A_10a_trace_supply_curves_aggregated_{region_type}.parquet",
        # All six candidate fits + R^2, kept locally as a QA/inspection artifact (not itself a
        # model input) -- still mirrored to ../ATLAS-Trade/data/model_inputs/ below.
        fit=PD + "/A_10_trace/A_10a_trace_supply_curves_fit_summary_{region_type}.parquet",
        # Best of {log_linear, sigma_anchored, sigma} per curve by R^2 (select_best_trace_fit) --
        # one row per curve with the winning model's parameters and a human-readable fit_equation,
        # so ATLAS-Trade can evaluate the selected curve without picking a fit type by hand. This is
        # the actual model input, hence data/model_inputs/ rather than data/processed_data/.
        selected_fit=MI + "/A_10a_trace_supply_curves_selected_fit_{region_type}.parquet",
        aggregated_ext=EXT_MI + "/A_10a_trace_supply_curves_aggregated_{region_type}.parquet",
        fit_ext=EXT_MI + "/A_10a_trace_supply_curves_fit_summary_{region_type}.parquet",
        selected_fit_ext=EXT_MI + "/A_10a_trace_supply_curves_selected_fit_{region_type}.parquet",
    log:
        "logs/a_10a_process_trace_supply_{region_type}.log"
    shell:
        "pixi run python scripts/run_a10a_process_trace_supply.py {input.region_map} {output.tidy} {output.aggregated} {output.fit} {output.selected_fit} {output.aggregated_ext} {output.fit_ext} {output.selected_fit_ext} --region-type {params.region_type} --input-dir {params.input_dir} > {log} 2>&1"


rule a_10b_plot_trace_supply_REMIND:
    """
    Generate TRACE supply curve PDF plots by REMIND region.
    Dedicated workflow for REMIND regions, staying close to helper/plot_trace_supply_curves_pdf.py.
    """
    input:
        aggregated=PD + "/A_10_trace/A_10a_trace_supply_curves_aggregated_REMIND.parquet",
        fit=PD + "/A_10_trace/A_10a_trace_supply_curves_fit_summary_REMIND.parquet",
        selected_fit=MI + "/A_10a_trace_supply_curves_selected_fit_REMIND.parquet",
        script="scripts/run_a10b_plot_trace_supply_REMIND.py",
        src="src/pre_processing/A_10b_trace_supply_curves_plots_REMIND.py",
    output:
        pdf=VIS + "/A_10_trace/A_10b_trace_supply_curves_plots_REMIND.pdf",
    log:
        "logs/a_10b_plot_trace_supply_REMIND.log"
    shell:
        "pixi run python scripts/run_a10b_plot_trace_supply_REMIND.py {input.aggregated} {input.fit} {input.selected_fit} {output.pdf} > {log} 2>&1"


rule a_10b_plot_trace_supply_ATLAS:
    """
    Generate TRACE supply curve PDF plots by ATLAS region.
    Dedicated workflow for ATLAS regions, mirroring the REMIND plotting stage with swapped axes
    (LCOX_combined on x, production_Mt on y) and fit overlays only for hbi and combined.
    """
    input:
        aggregated=PD + "/A_10_trace/A_10a_trace_supply_curves_aggregated_ATLAS.parquet",
        fit=PD + "/A_10_trace/A_10a_trace_supply_curves_fit_summary_ATLAS.parquet",
        selected_fit=MI + "/A_10a_trace_supply_curves_selected_fit_ATLAS.parquet",
        script="scripts/run_a10b_plot_trace_supply_ATLAS.py",
        src="src/pre_processing/A_10b_trace_supply_curves_plots_ATLAS.py",
    output:
        pdf=VIS + "/A_10_trace/A_10b_trace_supply_curves_plots_ATLAS.pdf",
    log:
        "logs/a_10b_plot_trace_supply_ATLAS.log"
    shell:
        "pixi run python scripts/run_a10b_plot_trace_supply_ATLAS.py {input.aggregated} {input.fit} {input.selected_fit} {output.pdf} > {log} 2>&1"


# ============================================================================
# STAGE A_11: STEEL-IQ GREY SUPPLY CURVES (fossil_unabated / scrap_eaf / combined)
# ============================================================================

rule a_11a_merge_steel_iq_supply_curves:
    """
    Merge per-region Steel-iq steel supply-curve CSVs (for the route(s) in 
    config["steel_iq"]["route_groups"][route_group]) into one tidy CSV per
    region_type x route_group, with rank/cumulative capacity recomputed and EUR/t cost added.
    """
    input:
        # Directory dependency only (its own mtime, i.e. mode folders added/removed directly
        # under it, e.g. a new scenario_*) - not a deep glob. Good enough to trigger a rerun when
        # a new mode folder is dropped in; editing files inside an existing mode folder won't be
        # detected.
        steel_iq_dir=STEEL_IQ_INPUT_DIR,
        script="scripts/run_a11a_merge_steel_iq_supply_curves.py",
        src="src/pre_processing/A_11a_merge_steel_iq_supply_curves.py",
    params:
        input_dir=STEEL_IQ_INPUT_DIR,
        region_type="{region_type}",
        route_group="{route_group}",
    resources:
        network_io=1,
    output:
        csv=PD + "/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv",
        csv_ext=EXT + "/data/processed_data/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv",
    log:
        "logs/a_11a_merge_steel_iq_supply_curves_{region_type}_{route_group}.log"
    shell:
        "pixi run python scripts/run_a11a_merge_steel_iq_supply_curves.py {output.csv} {output.csv_ext} "
        "--input-dir {params.input_dir} --region-type {params.region_type} --route-group {params.route_group} > {log} 2>&1"


rule a_7b_steel_iq_CO2_intensity:
    """
    Capacity-weighted average steel CO2 intensity per (Steel-iq scenario, region, route),
    computed bottom-up from Steel-iq plant-level CO2_total_per_t + capacity. Coexists with
    (does not feed into or replace) A_7_CBAM's top-down CBAM-benchmark approach.
    """
    input:
        steel_iq_csv="data/processed_data/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv",
        script="scripts/run_a7b_steel_iq_CO2_intensity.py",
        src="src/pre_processing/A_7b_steel_iq_CO2_intensity.py",
    output:
        parquet="data/model_inputs/A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet",
        parquet_ext=EXT_MI + "/A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet",
    params:
        region_type="{region_type}",
        route_group="{route_group}",
    log:
        "logs/a_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.log"
    shell:
        "pixi run python scripts/run_a7b_steel_iq_CO2_intensity.py {input.steel_iq_csv} {output.parquet} {output.parquet_ext} "
        "--region-type {params.region_type} --route-group {params.route_group} > {log} 2>&1"


rule a_11b_steel_iq_supply_curves:
    """
    Fit WorldSteel-anchored supply curves (linear/exponential/sigma) from the merged Steel-iq
    CSV, mirroring rule a_9b_gsct_supply_curves but sourced from Steel-iq instead of GSCT.
    """
    input:
        steel_iq_csv=PD + "/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv",
        worldsteel=lambda wildcards: MI + f"/A_4_steel_production_categorised_region_{wildcards.region_type}.parquet",
        script="scripts/run_a11b_steel_iq_supply_curves.py",
        src=["src/pre_processing/A_11b_steel_iq_supply_curves.py", "src/pre_processing/A_11_steel_iq_utils_curve_fitting.py"],
    params:
        region_type="{region_type}",
        route_group="{route_group}",
    output:
        points=PD + "/A_11a_steel_iq/A_11b_steel_iq_supply_curve_points_{region_type}_{route_group}.parquet",
        params=MI + "/A_11b_steel_iq_supply_curve_params_{region_type}_{route_group}.parquet",
    log:
        "logs/a_11b_steel_iq_supply_curves_{region_type}_{route_group}.log"
    shell:
        "pixi run python scripts/run_a11b_steel_iq_supply_curves.py {input.steel_iq_csv} {input.worldsteel} "
        "{output.points} {output.params} --region-type {params.region_type} --route-group {params.route_group} > {log} 2>&1"


def _a11d_capacity_inputs(wildcards):
    """Extra A_11d inputs for steel_iq.projection.quantity_basis 'steel_iq_capacity' ({} otherwise)."""
    if config["steel_iq"]["projection"].get("quantity_basis", "remind_production") != "steel_iq_capacity":
        return {}
    rt = wildcards.region_type
    return {
        "cap_combined_csv": PD + f"/A_11a_steel_iq/A_11a_steel_iq_supply_curves_{rt}_combined.csv",
        "cap_a5b_raw": MI + f"/A_5b_{rt}_regional_dri_share_and_steel_demand.parquet",
        "cap_a5d_trace": PD + "/A_5d_REMIND_income_capped_trajectory/A_5d_capping_trace.parquet",
        "cap_available_scrap": PD + f"/A_6d_REMIND-MFA_available_scrap/A_6d_REMIND-MFA_available_scrap_{rt}.parquet",
        "cap_worldsteel": MI + f"/A_4_steel_production_categorised_region_{rt}.parquet",
    }


def _a11d_capacity_args(wildcards):
    i = _a11d_capacity_inputs(wildcards)
    if not i:
        return ""
    return (
        f"--capacity-steel-iq-combined {i['cap_combined_csv']} --a5b-raw {i['cap_a5b_raw']} "
        f"--a5d-trace {i['cap_a5d_trace']} --available-scrap {i['cap_available_scrap']} "
        f"--worldsteel {i['cap_worldsteel']}"
    )


def _a11d_combined_parts(wildcards):
    """combined with steel_iq.projection.combined_from_parts: the fossil_unabated + scrap_eaf
    selected fits it is summed from ([] otherwise)."""
    if wildcards.route_group != "combined" or not config["steel_iq"]["projection"].get("combined_from_parts", False):
        return []
    return [
        f"data/model_inputs/A_11d_steel_iq_supply_curve_selected_fit_{wildcards.region_type}_{g}.parquet"
        for g in ("fossil_unabated", "scrap_eaf")
    ]


def _a11d_combined_parts_args(wildcards):
    parts = _a11d_combined_parts(wildcards)
    return f"--combined-from-parts {parts[0]} {parts[1]}" if parts else ""


rule a_11d_steel_iq_supply_curve_selection:
    """
    Fit all 8 candidate functional forms (zero-anchored, no WorldSteel/A_4 stretch) from the
    merged Steel-iq CSV, select the best one per the user's hierarchy of preferences, and build
    REMIND/ATLAS future-year projected curves (remind.default[0] scenario, via A_5b). Independent
    of rule a_11b_steel_iq_supply_curves -- does not read or modify its output.
    """
    input:
        # A_11d-only target groups (e.g. total) read the plants of their mapped A_11a route group
        steel_iq_csv=lambda wildcards: (
            "data/processed_data/A_11a_steel_iq/A_11a_steel_iq_supply_curves_"
            f"{wildcards.region_type}_{A11D_TARGET_GROUPS.get(wildcards.route_group, wildcards.route_group)}.csv"
        ),
        # Income-capped trajectory (A_5d) is used by default; set steel_iq.projection
        # .apply_income_cap: false in config.yaml to revert to the raw A_5b trajectory.
        a5b=lambda wildcards: (
            (
                "data/model_inputs/A_5d_REMIND_income_capped_dri_share_and_steel_demand.parquet"
                if wildcards.region_type == "REMIND"
                else "data/model_inputs/A_5d_ATLAS_income_capped_dri_share_and_steel_demand.parquet"
            )
            if config["steel_iq"]["projection"].get("apply_income_cap", True)
            else (
                "data/model_inputs/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet"
                if wildcards.region_type == "REMIND"
                else "data/model_inputs/A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet"
            )
        ),
        script="scripts/run_a11d_steel_iq_supply_curve_selection.py",
        src=["src/pre_processing/A_11d_steel_iq_supply_curve_selection.py", "src/pre_processing/A_11_steel_iq_utils_curve_fitting.py"],
        # MIC3 shifts + the iso3 -> REMIND mapping that selects the shifted plants
        mic3=[MIC3_DELTAS, PD + "/Remind_H12_unm49_iso3_region_mapping.csv"] if MIC3_ENABLED else [],
        # quantity_basis steel_iq_capacity only: A_11a combined, A_5b raw, A_5d trace, A_6d, A_4
        capacity=lambda wildcards: list(_a11d_capacity_inputs(wildcards).values()),
        # combined_from_parts: combined = horizontal sum of these two selected fits
        combined_parts=_a11d_combined_parts,
    params:
        region_type="{region_type}",
        route_group="{route_group}",
        mic3_flag=f"--mic3-deltas {MIC3_DELTAS}" if MIC3_ENABLED else "",
        capacity_args=_a11d_capacity_args,
        combined_parts_args=_a11d_combined_parts_args,
    output:
        fit_summary="data/processed_data/A_11_steel_iq/A_11d_steel_iq_supply_curve_fit_summary_{region_type}_{route_group}.parquet",
        selected_fit="data/model_inputs/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet",
        selected_fit_ext=EXT_MI + "/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet",
    log:
        "logs/a_11d_steel_iq_supply_curve_selection_{region_type}_{route_group}.log"
    shell:
        "pixi run python scripts/run_a11d_steel_iq_supply_curve_selection.py {input.steel_iq_csv} {input.a5b} "
        "{output.fit_summary} {output.selected_fit} {output.selected_fit_ext} --region-type {params.region_type} --route-group {params.route_group} "
        "{params.mic3_flag} {params.capacity_args} {params.combined_parts_args} > {log} 2>&1"


rule a_12a_mic3_steel_costs:
    """
    Production-weighted MIC3 (FORECAST) steel production costs per country / REMIND region, and
    the additive EUR/t cost shifts per config.yaml mic3.tracks that A_11d turns into the mic3_*
    Steel-iq scenario tracks. Only used when mic3.enabled is true.
    """
    input:
        cost=MIC3_INPUT_DIR + "/steel_production_cost.xlsx",
        production=MIC3_INPUT_DIR + "/steel_production.xlsx",
        region_map=PD + "/Remind_H12_unm49_iso3_region_mapping.csv",
        script="scripts/run_a12a_mic3_steel_costs.py",
        src="src/pre_processing/A_12a_mic3_steel_costs.py",
    params:
        input_dir=MIC3_INPUT_DIR,
        output_dir=PD + "/A_12_mic3",
    output:
        country=PD + "/A_12_mic3/A_12a_mic3_steel_costs_country.csv",
        region=PD + "/A_12_mic3/A_12a_mic3_steel_costs_region.csv",
        route_detail=PD + "/A_12_mic3/A_12a_mic3_steel_costs_route_detail.csv",
        deltas=MIC3_DELTAS,
    log:
        "logs/a_12a_mic3_steel_costs.log"
    shell:
        "pixi run python scripts/run_a12a_mic3_steel_costs.py --input-dir {params.input_dir} "
        "--output-dir {params.output_dir} > {log} 2>&1"


rule a_11c_steel_iq_supply_curves_plots:
    """
    Generate Steel-iq supply curve PDF plots by region, one PDF per mode, mirroring
    a_9c_gsct_supply_curves_plots.
    """
    input:
        points=PD + "/A_11a_steel_iq/A_11b_steel_iq_supply_curve_points_{region_type}_{route_group}.parquet",
        params=MI + "/A_11b_steel_iq_supply_curve_params_{region_type}_{route_group}.parquet",
        script="scripts/run_a11c_steel_iq_supply_curves_plots.py",
        src="src/pre_processing/A_11c_steel_iq_supply_curves_plots.py",
    params:
        region_type="{region_type}",
    output:
        pdf_dir=directory(VIS + "/A_11a_steel_iq/A_11c_steel_iq_supply_curves_{region_type}_{route_group}_plots"),
    log:
        "logs/a_11c_steel_iq_plots_{region_type}_{route_group}.log"
    shell:
        "pixi run python scripts/run_a11c_steel_iq_supply_curves_plots.py {input.points} {input.params} {output.pdf_dir} --region-type {params.region_type} > {log} 2>&1"


# ============================================================================
# UTILITY RULES
# ============================================================================

rule clean:
    """Remove all output files and logs."""
    params:
        pd=PD, mi=MI, logs=LOGS,
    shell:
        """
        rm -rf {params.pd}/*
        rm -rf {params.mi}/*
        rm -rf {params.logs}/
        """

rule clean_logs:
    """Remove logs only."""
    params:
        logs=LOGS,
    shell:
        """
        rm -rf {params.logs}/
        """

rule dag:
    """Generate a visualization of the workflow DAG."""
    shell:
        """
        snakemake --dag | dot -Tpng > workflow_dag.png
        echo "DAG saved to workflow_dag.png"
        """
