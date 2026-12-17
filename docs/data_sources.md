# Data Sources

None of the raw datasets are downloaded automatically or shipped in this repo. Obtain each dataset
below and place it under the raw-data root, `data/raw_data/` by default. To keep the raw data
elsewhere (e.g. on a network drive), set `ATLAS_RAW_DATA` (or `paths.raw_data` in `config.yaml`);
CBAM/ETS files are read from `<raw data>/CBAM_data/` unless `ATLAS_CBAM_DATA` is set.

Every location below is defined once in `config/paths.py`.

## Trade & tariffs (CEPII)

| Dataset | Path under the raw-data root | Source |
|---|---|---|
| BACI bilateral trade, HS96, V202601 | `BACI_HS96_V202601/BACI_HS96_Y{year}_V202601.csv` (years found on disk are used) | [CEPII BACI](https://www.cepii.fr/CEPII/en/bdd_modele/bdd_modele_item.asp?id=37) |
| MAcMap-HS6 tariffs | `BACI_mmhs6/mmhs6_{year}.csv` (years in `tariff_years`) | [CEPII MAcMap-HS6](https://www.cepii.fr/cepii/en/bdd_modele/bdd_modele_item.asp?id=12) |

CEPII datasets require a (free) registration.

## Transport costs

| Dataset | Path under the raw-data root | Source |
|---|---|---|
| UNCTAD transport costs, 2016–2021 | `UNCTAD_Transport_Costs/filtered_transport_costs_{year}.csv` (pre-filtered) | [UNCTADstat – Transport Costs](https://unctadstat.unctad.org/datacentre/dataviewer/US.TransportCosts) |
| OECD International Transport and Insurance Costs (ITIC) bulk file | `OECD_ITIC2026_bulkfile.csv` | [OECD Data Explorer – ITIC](https://data-explorer.oecd.org/vis?df[ds]=dsDisseminateFinalDMZ&df[id]=DSD_ITIC%40DF_ITIC&df[ag]=OECD.SDD.TPS&df[vs]=1.0) (*Bulk download*) |

!!! note "Pre-filtered UNCTAD files"
    The pipeline reads the pre-filtered `filtered_transport_costs_{year}.csv` files. Rule
    `a_3a_unctad_filtering` can rebuild them from the raw UNCTAD archives
    (`US_TransportCosts_<year><year>.csv.7z`), but the raw files are very large and the rule writes
    into the raw-data folder; it only runs when the filtered files are missing. The filtered files
    are intended to be published in a data pool.

## Steel production, capacity & cost curves

| Dataset | Path under the raw-data root | Source |
|---|---|---|
| World Steel Association production statistics | `World_Steel/{category}_2023-10-23.xlsx` (categories in `ws_product_categories`) | World Steel Association. **Proprietary, not redistributable**; requires a data subscription. |
| GEM Global Iron and Steel Tracker | `GEM_iron_steel_tracker/` (file names in `gem_capacity`) | [Global Energy Monitor](https://globalenergymonitor.org/projects/global-iron-and-steel-tracker/), June 2026 V1 |
| OECD crude steelmaking capacity | `OECD_steel_capacity/OECD_crude_steel_capacity.csv` (`oecd_capacity.file`) | OECD Data Explorer, dataflow `OECD.STI.SIP` `DSD_STEEL_CAPACITY@DF_CRUDE_STEEL` (total equipment, annual). Rename the download to the configured file name. |
| TRACE steel/HBI marginal-cost supply curves | `TRACE_supply_curves_steel_hbi/{REMIND,ATLAS}/<year>/` | PyPSA-based TRACE model output (Schumm, L., Tautorus, J., and Ueckerdt, F., 2026; unpublished, obtain from the authors) |
| Steel-iq plant-level cost curves | `Steel-iq_cost_curves/scenario_<name>/…` | Steel-iq model output (unpublished, obtain from the authors) |
| MIC3 (FORECAST) steel costs and production | `MIC3/<mic3.input_set>/steel_production_cost.xlsx`, `steel_production.xlsx` | FORECAST industry model output (unpublished) |

## REMIND & REMIND-MFA (PIK)

| Dataset | Path under the raw-data root | Source |
|---|---|---|
| REMIND scenario runs | `REMIND_steel_demands/REMIND_generic_SSP2-{scenario}-AMT.mif` (`remind.scenarios`) | PIK REMIND runs, see citation below |
| REMIND macro drivers | `REMIND_MR_DRIVERS/f_gdp.cs3r`, `st_population.cs4r` | REMIND input data |
| REMIND-MFA steel | `REMIND_MFA/steel/steel_market__manufacturing.csv`, `scrap_pool__steel_production_scrap_based.csv`, `scrap_pool__excess_scrap.csv`, `eol_management__scrap_market.csv`, `scrap_market__scrap_pool.csv` | [REMIND-MFA](https://github.com/pik-piam/remind-mfa) output |
| REMIND-MFA plastics | `REMIND_MFA/plastics/production_by_region_year.csv`, `primary_market__fabrication.csv` | [REMIND-MFA](https://github.com/pik-piam/remind-mfa) output |

The REMIND-MFA folder can be relocated separately with `ATLAS_MFA_INPUT_DIRECTORY`.

REMIND: Baumstark, L., Bauer, N., Benke, F., et al.: *REMIND2.1: transformation and innovation
dynamics of the energy-economic system within climate and sustainability limits*, Geosci. Model
Dev., 14, 6571–6603, [doi:10.5194/gmd-14-6571-2021](https://doi.org/10.5194/gmd-14-6571-2021), 2021.

## CBAM & EU ETS

| Dataset | Path under the CBAM-data root | Source |
|---|---|---|
| CBAM CO2-intensity benchmarks | `CO2_steel_intensities_CBAM_benchmarks.csv` | **TODO**: EU CBAM benchmark values, exact publication to be linked |
| EU ETS price projections | `EU-ETS-price_projections.xlsx` | **TODO**: source to be confirmed |
| CBAM free-allocation factor | `free-allocations-cbam-factor.xlsx` | **TODO**: source to be confirmed |

## Region mappings

| Dataset | Path under the raw-data root | Used by |
|---|---|---|
| REMIND H12 / ISO3 region mapping | `regionmappingH12.csv` | A_1; also copied unchanged to the model inputs |
| ATLAS 27 ↔ REMIND 12 crosswalk | `regionmapping_ATLAS28_REMIND12.csv` | A_1b (adds `ATLAS_CODE`) |

## Hand-curated inputs in this repo

`data/processed_data/A_3d1_manually_reviewed/A_3d1_manual_reviewed_outliers_HS{hs}.csv` holds a few
confirmed BACI data-entry fixes (sourced by hand from WITS/Comtrade, one file per HS chapter). They
are committed to git and are a genuine input of `a_3d2_cross_country_correction`.
