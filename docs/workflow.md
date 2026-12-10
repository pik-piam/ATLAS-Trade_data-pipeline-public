# Snakemake Workflow

The pipeline is defined in the root-level `Snakefile` and configured by `config.yaml`. Every rule
calls a thin runner script through pixi and logs to its own file:

```
pixi run python scripts/run_XXX.py <args...> > logs/<rule>.log 2>&1
```

## `config.yaml` at a glance

| Section | Purpose |
|---|---|
| `paths` | Data roots (raw data, CBAM data, processed data, model inputs, logs, model repo). Environment variables override them, see `config/paths.py` |
| `years`, `currency_conversion_fallback` | Year range, constant-USD year, pre-1999 USD→EUR rates |
| `transport_years`, `transport_year_mapping`, `transport_params` | Years covered by UNCTAD/OECD transport data and how other BACI years map onto them |
| `tariff_years`, `tariff_year_mapping` | Same for the MAcMap-HS6 tariff years |
| `region_types`, `region_mappings`, `additional_region_columns` | The two region sets (`REMIND`, `ATLAS`) and their columns |
| `unctad`, `hs_chapters` | HS-code lists and the HS2 chapters processed end to end: 26, 39, 40, 72, 73 |
| `worldsteel_*`, `hs_to_worldsteel_map`, `plastics_*`, `hs_to_plastics_map`, `a3e_hs_chapter_exclude_categories` | HS6 → product-category mapping used by A_3e and A_4 |
| `plastics_mfa`, `steel_mfa` | REMIND-MFA ingest settings (material filter; ISO3 or H12 resolution) |
| `export_mix_index` | A_3h settings |
| `outlier_correction`, `outlier_correction_cross_country_A3d` | A_3d2 correction thresholds |
| `trace` | TRACE year settings and ore cost |
| `steel_iq` | Route groups, A_11d projection settings (scenarios, capacity basis incl. A_11e country reconciliation, combined method) |
| `mic3` | MIC3 cost-shift tracks for A_11d |
| `remind` | REMIND scenarios and share variables |
| `oecd_capacity`, `gem_capacity`, `income_cagr_cap` | Capacity data (A_5e/A_5f) and the income-group growth caps (A_5c/A_5d) |
| `atlas_region_mirror` | Hard-coded ATLAS→REMIND broadcast used by the A_7 ATLAS mirror only |
| `cbam`, `ets` | CBAM technologies and ETS year range / bounds |

`config/definitions.py` predates `config.yaml` and is still imported by the A_1/A_1b region
scripts and the UNCTAD track; a few values exist in both places.

## Pipeline DAG

```mermaid
flowchart TD
    A1[A_1 REMIND region mapping] --> A1b[A_1b + ATLAS codes]

    A1b --> A2[A_2 BACI trade ×year ×HS]
    A1b --> A2b[A_2b tariffs ×tariff year ×HS]
    A2 --> A2c[A_2c trade + tariffs]
    A2b --> A2c

    A3au[A_3a UNCTAD filtering] --> A3bu[A_3b UNCTAD steel] --> A3cu[A_3c UNCTAD regional]
    A3ao[A_3a OECD bulk] --> A3bo[A_3b OECD steel] --> A3co[A_3c OECD regional]

    A2c --> A3d[A_3d merge trade + transport costs]
    A3bu --> A3d
    A3cu --> A3d
    A3bo --> A3d
    A3co --> A3d
    A3d --> A3d2[A_3d2 manual review + cross-country correction]
    A3d2 --> A3e[A_3e categorisation] --> A3f[A_3f regional aggregation]
    A3d2 --> A3h[A_3h export mix index]

    A1b --> A4[A_4 WorldSteel production]
    A4c[A_4c plastics production]
    A6c[A_6c plastics fabrication]

    A5a[A_5a REMIND shares ×scenario] --> A5b[A_5b REMIND]
    A1b --> A6[A_6 MFA fabrication] --> A6b[A_6b regional]
    A6 --> A5bA[A_5b ATLAS]
    A5b --> A5bA
    A1b --> A6d[A_6d available scrap]

    A1b --> A5e[A_5e GEM capacity] --> A5c[A_5c income-group bounds]
    A5b --> A5d[A_5d capped trajectories REMIND + ATLAS]
    A5c --> A5d
    A6d --> A5d

    A5b --> A7[A_7 CBAM intensities] --> A7A[A_7 ATLAS mirror]
    A1 --> A8[A_8 EU ETS prices]
    A1b --> A10a[A_10a TRACE supply curves]

    A11a[A_11a Steel-iq merge] --> A7b[A_7b Steel-iq CO2 intensity]
    A11a --> A11e[A_11e capacity reconciliation]
    A4 --> A11e
    A5e --> A11e
    A1b --> A5f[A_5f OECD capacity] --> A11e
    A12a[A_12a MIC3 cost shifts] --> A11d
    A11a --> A11d[A_11d Steel-iq fit selection + projection]
    A11e --> A11d
    A5d --> A11d
    A6d --> A11d
```

The trade/transport branch (A_2/A_3), production (A_4), REMIND/MFA (A_5/A_6), CO2 policy
(A_7/A_8) and supply curves (A_10/A_11) are largely independent and run in parallel with
`--cores all`.

## Stages

### A_1 — Region mappings

| Rule | Inputs | Outputs |
|---|---|---|
| `a_1_region_mapping` | `regionmappingH12.csv` (raw) | `Remind_H12_unm49_iso3_region_mapping.{csv,json}` |
| `a_1_model_region_mapping` | `regionmappingH12.csv` (raw) | unchanged copy in `data/model_inputs/` (model input) |
| `a_1b_region_mapping_atlas` | A_1 CSV, `regionmapping_ATLAS28_REMIND12.csv` | `Combined_REMIND_ATLAS_unm49_iso3_region_mapping.{csv,json}` (adds `ATLAS_CODE`; used by nearly every rule) |

### A_2 — BACI trade & tariffs

Split by `year × hs_chapter`.

| Rule | Inputs | Outputs |
|---|---|---|
| `a_2_baci_filtering_bulk` | raw BACI year file | all configured HS chapters in one streamed pass |
| `a_2_baci_filtering` | bulk parquet, region map | `A_2a_BACI_steel_trade/…HS{hs}_Y{year}.parquet` |
| `a_2b_tariffs_filtering_bulk`, `a_2b_tariffs_filtering` | raw `mmhs6_{year}.csv`, region map | `A_2b_BACI_tariffs_steel/…HS{hs}_Y{year}.parquet` |
| `a_2c_baci_tariffs_merge` | A_2a + the nearest tariff year (`tariff_year_mapping`) | `A_2c_BACI_trade_with_tariffs/…` |

### A_3 — Transport costs, correction, categorisation, aggregation

| Rule | Inputs | Outputs |
|---|---|---|
| `a_3a_unctad_filtering` | raw UNCTAD archives | `filtered_transport_costs_{year}.csv` in the raw-data folder. Only runs if those files are missing (see [Data Sources](data_sources.md#transport-costs)) |
| `a_3b_unctad_steel_filtering`, `a_3c_unctad_aggregation` | A_3a files | UNCTAD costs per ISO3 pair and per region pair |
| `a_3a_oecd_filtering_bulk`, `a_3b_oecd_steel_filtering`, `a_3c_oecd_aggregation` | OECD ITIC bulk file | OECD costs per ISO3 pair and per region pair |
| `a_3d_baci_unctad_merge` | A_2c, UNCTAD and OECD costs (transport year via `transport_year_mapping`) | `A_3d_merged_trade/…`, both cost sources as separate columns |
| `a_3d2_cross_country_correction` | all years of A_3d for one HS chapter, that chapter's manual-review CSV | `A_3d2_cross_country_corrected_trade/…` + audit log. Applies the hand-curated fixes, then corrects rows whose price deviates both from their own history (p_ratio_t) and from other countries in the same year (p_ratio_c). Editing a review CSV invalidates that chapter's downstream chain |
| `a_3e_categorisation` | A_3d2 output | `A_3e_categorised_trade/…` with product categories |
| `a_3f_regional_aggregation` | all A_3e files | `A_3f_…_{region_type}.parquet` (model input) |
| `a_3h_export_mix_index` | A_3d2 output for `export_mix_index.hs_chapters` | `A_3h_export_mix_index_{region_type}.parquet` (model input) |

### A_4 — Production

| Rule | Inputs | Outputs |
|---|---|---|
| `a_4_worldsteel_iso3_by_category` | WorldSteel workbook per category, region map | `A_4_steel_production_iso3/…{category}.parquet` |
| `a_4_worldsteel_regional_aggregation` | all category files | `A_4_steel_production_categorised_region_{region_type}.parquet` (model input) |
| `a_4c_plastics_production` | REMIND-MFA plastics production | `A_4c_plastics_production_REMIND.parquet` (model input) |

### A_5 — REMIND trajectories and capacity

| Rule | Inputs | Outputs |
|---|---|---|
| `a_5a_remind_shares` | REMIND `.mif` per scenario | `A_5a_REMIND_steel_data/A_5a_steel_data_{scenario}.parquet` |
| `a_5b_remind_regional_aggregation` | all A_5a files | `A_5b_REMIND_…parquet` (model input) |
| `a_5b_atlas_regional_aggregation` | A_5b REMIND, A_6 | `A_5b_ATLAS_…parquet` (model input), downscaled with ISO3 MFA demand weights |
| `a_5e_gem_units`, `a_5e_gem_capacity_iso3`, `a_5e_gem_capacity_regional` | GEM tracker workbooks | GEM capacity stock (BOF, EAF_IF, combined) per country / region, yearly and rolling 5-year growth |
| `a_5f_oecd_capacity_iso3` | OECD capacity CSV, region map | `A_5_OECD_steel_capacity/OECD_steel_capacity_iso3.parquet` (read by A_11e) |
| `a_5c_income_cagr_bounds` | GEM rolling growth (REMIND), REMIND GDP and population | historical growth bounds per World Bank income band and technology |
| `a_5d_remind_income_capped_trajectory`, `a_5d_atlas_income_capped_trajectory` | A_5b, A_5c bounds, A_6d scrap | A_5b schema with the 5-year growth of non-DRI, BF-BOF and scrap-EAF production capped by the income-band bounds (2025–2050), and scrap-EAF additionally capped at available scrap; read by A_11d |

### A_6 — REMIND-MFA

| Rule | Inputs | Outputs |
|---|---|---|
| `a_6_mfa_fabrication` | `steel_market__manufacturing.csv`, region map | `A_6_MFA_fabrication_data.parquet` (ISO3, Mt) |
| `a_6b_mfa_fabrication_regional_aggregation` | A_6 | `A_6b_MFA_fabrication_data_{region_type}.parquet` (model input) |
| `a_6c_plastics_fabrication` | `primary_market__fabrication.csv` | `A_6c_plastics_fabrication_data_REMIND.parquet` (model input) |
| `a_6d_remind_mfa_available_scrap` | REMIND-MFA scrap flows, region map | `A_6d_REMIND-MFA_available_scrap_{iso3,REMIND,ATLAS}.parquet` (REMIND/ATLAS are model inputs) |

With `steel_mfa.region_resolution: H12`, REMIND-MFA steel data is already at REMIND resolution and
no ATLAS tables are built for A_5b, A_6b, A_6d or A_11d.

**Scrap flows (A_6d).** Recovered end-of-life scrap enters the scrap market, where it is traded, and
then the scrap pool, which also receives new scrap from forming and manufacturing. The pool splits
into scrap used in steelmaking (`value_mt`) and excess scrap (`excess_scrap_mt`, excluded). The
end-of-life flows are carried along for comparison only.

### A_7 / A_8 — CO2 intensities and carbon prices

| Rule | Inputs | Outputs |
|---|---|---|
| `a_7_cbam_processing` | CBAM benchmarks, A_5b REMIND | `A_7_CBAM_merged.parquet` (model input) |
| `a_7_atlas_mirror` | A_7 | `A_7_CBAM_merged_ATLAS.parquet` (model input) |
| `a_7b_steel_iq_CO2_intensity` | A_11a CSV | `A_7b_steel_iq_CO2_intensity_{region_type}_{route_group}.parquet` (model input) |
| `a_8_ets_price_projections` | ETS price projections, CBAM factor, A_1 map | `A_8_EU_ETS_price_projections.parquet` (model input) |

### A_10 — TRACE green supply curves

`a_10a_process_trace_supply` (per region type) reads every year folder of the TRACE export, fits
six candidate forms per region, product and year and selects the best of log_linear /
sigma_anchored / sigma by R². Outputs: tidy, aggregated and fit-summary tables in
`processed_data/A_10_trace/`, and `A_10a_trace_supply_curves_selected_fit_{region_type}.parquet`
(model input).

### A_11 / A_12 — Steel-iq grey supply curves

| Rule | Inputs | Outputs |
|---|---|---|
| `a_11a_merge_steel_iq_supply_curves` (×region type ×route group) | Steel-iq plant CSVs, all `scenario_*` folders | one merged plant ladder CSV with EUR/t costs |
| `a_11e_steel_iq_capacity_reconciliation` (×region type) | A_11a combined ladder, A_4 ISO3 crude production, OECD (A_5f) and GEM (A_5e) capacity | per-country plant factors (stretch under-reported, squeeze idle capacity), see `steel_iq.projection.capacity_basis.country_reconciliation` |
| `a_12a_mic3_steel_costs` | MIC3 cost and production workbooks | EUR/t cost shifts per route group and year (when `mic3.enabled`) |
| `a_11d_steel_iq_supply_curve_selection` (×region type ×route group) | A_11a, A_5d (or A_5b), A_11e factors, A_6d, MIC3 shifts | `A_11d_…selected_fit_{region_type}_{route_group}.parquet` (model input) and a fit summary |

A_11d fits eight candidate forms to the zero-anchored price ladder and selects among the strictly
convex, increasing exp/power forms. With `quantity_basis: steel_iq_capacity` (default), each curve
ends at the (A_11e-reconciled) Steel-iq plant capacity, and the 2030–2050 curves grow that capacity
with the income-capped REMIND trajectory (A_5d). `combined` is built from the pooled fossil_unabated + scrap_eaf
ladders (`combined_method: merged_ladder`); `total` reuses the combined plants stretched to total
REMIND production.

## Common commands

```powershell
# Dry run (always do this first)
pixi run python -m snakemake --dry-run

# Build everything
pixi run python -m snakemake --cores all --resources network_io=2

# Build one specific output
pixi run python -m snakemake data/model_inputs/A_8_EU_ETS_price_projections.parquet --cores 1

# Unlock after an interrupted run
pixi run python -m snakemake --unlock
```

!!! tip "Wildcarded rules"
    Most rules have `{year}`/`{hs}`/`{region_type}`/`{route_group}`/`{scenario}`/`{category}`
    wildcards. Invoking a rule by name runs it for every wildcard combination; pass the full output
    path to build a single file.
