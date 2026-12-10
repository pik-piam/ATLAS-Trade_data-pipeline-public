# Data Structure

```
data/
├── raw_data/         # External inputs (see Data Sources); usually relocated via ATLAS_RAW_DATA. Gitignored.
├── processed_data/   # Intermediate outputs. Gitignored, except A_3d1_manually_reviewed/.
└── model_inputs/     # Model inputs read by ATLAS-Trade. Gitignored.
```

None of the data is tracked in git except the hand-curated A_3d1 review CSVs (see
[Data Sources](data_sources.md#hand-curated-inputs-in-this-repo)). Run the pipeline to produce the
rest.

## `data/processed_data/`

One subfolder per stage, named after the stage, plus the region mappings at the top level:

```
processed_data/
├── Remind_H12_unm49_iso3_region_mapping.{csv,json}            # A_1
├── Combined_REMIND_ATLAS_unm49_iso3_region_mapping.{csv,json} # A_1b, used by nearly every rule
├── A_2a_BACI_steel_trade_bulk_fltrd/   A_2a_BACI_steel_trade/
├── A_2b_BACI_tariffs_bulk_fltrd/       A_2b_BACI_tariffs_steel/     A_2c_BACI_trade_with_tariffs/
├── A_3a_OECD_bulk_fltrd/  A_3b_{UNCTAD,OECD}_trans_costs_fltrd/  A_3c_{UNCTAD,OECD}_reg_trans_costs/
├── A_3d_merged_trade/     A_3d1_manually_reviewed/  A_3d2_cross_country_corrected_trade/
├── A_3e_categorised_trade/
├── A_4_steel_production_iso3/
├── A_5_OECD_steel_capacity/  A_5a_REMIND_steel_data/  A_5c_historical_income_cagr_bounds/
├── A_5d_REMIND_income_capped_trajectory/  A_5e_GEM_steel_capacity/
├── A_6d_REMIND-MFA_available_scrap/
├── A_10_trace/
├── A_11a_steel_iq/  A_11_steel_iq/
└── A_12_mic3/
```

## Naming convention

Per-year and per-HS-chapter files follow

```
<stage>_<description>_iso3_HS<chapter>_Y<year>.parquet
```

e.g. `A_2a_BACI_steel_trade_iso3_HS72_Y2020.parquet`. With `hs_chapters: [26, 39, 40, 72, 73]`
(iron ore, plastics, rubber, iron & steel, steel articles) and about 30 BACI years, each `A_2`/`A_3`
stage writes up to ~150 files before A_3f combines them.

Region-set-dependent outputs end in `_REMIND` or `_ATLAS`; Steel-iq outputs also carry the route
group (`_combined`, `_fossil_unabated`, `_scrap_eaf`, `_total`).

## `data/model_inputs/`

The model inputs; see [Outputs](outputs.md). Each one is also copied to the model repo's
`data/model_inputs/`.
