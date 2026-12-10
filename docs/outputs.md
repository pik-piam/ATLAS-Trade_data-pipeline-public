# Outputs

The pipeline exists to build the inputs of
[pik-piam/ATLAS-Trade-public](https://github.com/pik-piam/ATLAS-Trade-public/). `rule all` requests
exactly the files below. Each is written to this repo and copied to
`<model repo>/data/model_inputs/` (default `../ATLAS-Trade-public`, override with
`ATLAS_TRADE_REPO`).

## Model inputs

`{region_type}` is `REMIND` (12 H12 regions) or `ATLAS` (27 regions). Steel-iq files additionally
carry a route group: `combined`, `fossil_unabated`, `scrap_eaf`, and for A_11d also `total`.

| File | Stage | Content |
|---|---|---|
| `regionmappingH12.csv` | A_1 | REMIND H12 ↔ ISO3 mapping (copied unchanged from the raw data) |
| `A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet` | A_3f | Bilateral trade (quantity, value in USD and EUR), tariffs and UNCTAD/OECD transport costs by year, exporter/importer region and product category; includes the `primary_plastics` category |
| `A_3h_export_mix_index_{region_type}.parquet` | A_3h | Per year and exporter region: the HS72_core export unit value split into a product-mix and a within-product price effect (shift-share at HS6 and category level, plus exporter × HS6 × importer fixed effects). Read by the model's `mix_adjusted` calibration price basis |
| `A_4_steel_production_categorised_region_{region_type}.parquet` | A_4 | Steel production by WorldSteel product category, region and year |
| `A_4c_plastics_production_REMIND.parquet` | A_4c | Primary plastics production (REMIND-MFA), A_4 schema with `category = primary_plastics` |
| `A_5b_{REMIND,ATLAS}_regional_dri_share_and_steel_demand.parquet` | A_5b | REMIND steel demand, production by technology and technology shares per region, scenario and year. The ATLAS table downscales REMIND production to ATLAS regions with ISO3 MFA fabrication-demand weights |
| `A_6b_MFA_fabrication_data_{region_type}.parquet` | A_6b | Steel fabrication demand (REMIND-MFA, Mt) by region and year |
| `A_6c_plastics_fabrication_data_REMIND.parquet` | A_6c | Primary plastics fabrication demand (REMIND-MFA, Mt), A_6b schema |
| `A_6d_REMIND-MFA_available_scrap_{REMIND,ATLAS}.parquet` | A_6d | Available steel scrap for steelmaking (`value_mt`, REMIND-MFA scrap-based production input incl. new scrap) with excess-scrap and end-of-life comparison columns. Kept in `data/processed_data/A_6d_REMIND-MFA_available_scrap/` in this repo |
| `A_7_CBAM_merged.parquet`, `A_7_CBAM_merged_ATLAS.parquet` | A_7 | CBAM benchmark CO2 intensities merged with REMIND technology shares, incl. `Weighted_CO2_intensity`; the ATLAS file broadcasts each REMIND region's rows to its ATLAS regions (`atlas_region_mirror`) |
| `A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet` | A_7b | Capacity-weighted CO2 intensity of the Steel-iq plants per scenario, region and route |
| `A_8_EU_ETS_price_projections.parquet` | A_8 | EU ETS carbon-price projections (LOW/MID/HIGH/MAX/MIN) and CBAM free-allocation factor, 2023–2050 |
| `A_10a_trace_supply_curves_selected_fit_{region_type}.parquet` | A_10a | TRACE green (HBI/DRI) supply curve per region, product and year: best of log_linear / sigma_anchored / sigma by R², with parameters and a `fit_equation` |
| `A_10a_trace_supply_curves_aggregated_{region_type}.parquet` | A_10a | The underlying TRACE supply points. Kept in `data/processed_data/A_10_trace/` in this repo |
| `A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet` | A_11d | Steel-iq grey supply curve per scenario, region and year (`baseline` plus 2030–2050). Each curve ends at the Steel-iq plant capacity, reconciled per country first (A_11e) and grown with the income-capped REMIND trajectory (A_5d) for future years. Eight candidate forms are fitted to the zero-anchored price ladder; the selected fit is a strictly convex, increasing exp/power form. Scenario tracks: `baseline_2026`, iron-ore/coal price shocks, and MIC3 cost-shift tracks (`mic3_*`) |

## Notable intermediate files

| File (under `data/processed_data/`) | Stage | Content |
|---|---|---|
| `A_3d2_cross_country_corrected_trade/A_3d2_cross_country_audit_log_HS{hs}.parquet` | A_3d2 | Every outlier candidate with its p_ratio_t / p_ratio_c and the correction applied |
| `A_5c_historical_income_cagr_bounds/A_5c_income_cagr_bounds.parquet` | A_5c | Min/max historical 5-year capacity growth per income band and technology (GEM) |
| `A_5d_REMIND_income_capped_trajectory/A_5d_{capping,scrap_availability_cap}_trace.parquet` | A_5d | Where and by how much the REMIND trajectories were capped |
| `A_10_trace/A_10a_trace_supply_curves_fit_summary_{region_type}.parquet` | A_10a | All six candidate TRACE fits with R² (also copied to the model repo) |
| `A_11_steel_iq/A_11d_steel_iq_supply_curve_fit_summary_{region_type}_{route_group}.parquet` | A_11d | All eight candidate Steel-iq fits |
| `A_11_steel_iq/A_11e_capacity_reconciliation_{countries,regions}_{region_type}.parquet` | A_11e | Per-country plant factors applied by A_11d, and a per-region summary |

A few rules also copy intermediate files to the model repo (A_1b mapping, A_5d trajectories, A_6
ISO3 fabrication data, A_11a merged Steel-iq CSVs); the model does not read them.
