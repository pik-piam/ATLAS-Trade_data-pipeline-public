# Outputs

## Feeding the ATLAS-Trade model

Every rule that produces a final model input writes it to **two locations simultaneously**:

- this repo's `data/model_inputs/` (and, for a couple of stages, `data/processed_data/` /
  `data/data_visualisation/`)
- a sibling checkout of the downstream model repo: `../ATLAS-Trade/data/model_inputs/…`

That downstream repository is **[pik-piam/ATLAS-Trade](https://github.com/pik-piam/ATLAS-Trade/)**.
This pipeline exists purely to prepare its inputs — the actual trade modelling happens there, not
in this repo. If `../ATLAS-Trade` isn't checked out as a sibling directory to this pipeline, the
external-copy step of each rule will fail even though the local `data/model_inputs/` copy
succeeds.

## Final deliverables (`data/model_inputs/`)

| File | Format | Produced by | Description |
|---|---|---|---|
| `Remind_H12_unm49_iso3_region_mapping.{csv,json}` | CSV + JSON | A_1 | UN M49 / ISO3 / REMIND H12 region mapping |
| `Combined_REMIND_ATLAS_unm49_iso3_region_mapping.{csv,json}` | CSV + JSON | A_1b | Same, extended with `ATLAS_CODE` |
| `A_3f_categorised_regional_bilateral_trade_and_transport_costs_{REMIND,ATLAS}.parquet` | Parquet | A_3f | Core dataset: categorised bilateral steel trade + UNCTAD/OECD transport costs, regionally aggregated |
| `A_3h_export_mix_index_{REMIND,ATLAS}.parquet` | Parquet | A_3h | Per (year, exporter region): split of the HS72_core export unit value into product mix and within-product price, from inter-region iso3 × HS6 flows (A_3d2). Columns: `exports_t`, `v_kusd`, `v_keur`, `uv_eur_per_t`; shift-share indices `uv_idx` = `mix_idx_hs6` × `price_idx_hs6` (and `mix_idx_cat`/`price_idx_cat` at category level), all relative to that year's world average; `mix_adj_uv_eur_per_t` = `uv_eur_per_t` / `mix_idx_hs6`; exporter effects `fe_all`/`fe_carbon` from a tonnage-weighted exporter × HS6 × importer fixed-effects regression on ln unit values (country effects averaged to regions, tonnage-weighted mean = 1 per year; `fe_carbon` uses carbon-steel grades only) with their `r2_fe_*`; grade tonnage shares `share_{iron,carbon,stainless,alloy}`; `n_hs6`; destination split of the price index (chained after the product step, so `mix_idx_*` is unchanged): `price_idx_*` = `dest_idx_*` (exporter's own products valued at world prices in its own destination regions vs at world prices overall) × `price_net_idx_*` (own prices vs world prices for the same product in the same destination region), at HS6 and category level, and `mix_dest_adj_uv_eur_per_t` = `uv_eur_per_t` / (`mix_idx_hs6` × `dest_idx_hs6`). Rows without a quantity are dropped, so tonnes equal A_3f's HS72_core exactly but values are slightly lower. Read by ATLAS-Trade's `mix_adjusted` calibration price basis |
| `A_4_steel_production_categorised_region_{REMIND,ATLAS}.parquet` | Parquet | A_4b | Regional steel production by WorldSteel product category |
| `A_5b_REMIND_regional_dri_share_and_steel_demand.parquet` | Parquet | A_5b | REMIND steel demand and technology-level production by region/scenario/year: `raw_steel_demand_mt`, the per-technology absolute quantities from A_5a (`BF_BOF`, `BF_BOF_CCS`, `DRI_H2_EAF`, `DRI_NG_EAF`, `DRI_NG_EAF_CCS`, `SCRAP_EAF`, `Total_DRI_Steel`, `Total_BF_BOF_Steel`), and the derived shares (`DRI_Share`, `SCRAP_Share`, `BF_BOF_Share`, `DRI_plus_BF_BOF_Share`) |
| `A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet` | Parquet | A_5b (ATLAS) | Full ATLAS-region counterpart of the REMIND file above — same columns (`raw_steel_demand_mt`, the per-technology tonnage, and all four shares), downscaled from REMIND regional production using ISO3-level MFA fabrication-demand shares as weights, computed per ISO3 against its *true* REMIND region — correctly handles the 4 ATLAS regions that straddle two REMIND regions (NEU, OZE, CHA, REF). This is a derived approximation, not an independent production estimate: fabrication *demand* share is used as a proxy for *production* share, which is weakest for the BF-BOF-related columns since blast-furnace capacity is concentrated in a few producers per bloc while MFA demand is diffuse across all consuming countries. Replaces the previous pragmatic `atlas_region_mirror` broadcast (still used by A_7's ATLAS mirror below) — notably, Korea is weighted against its true REMIND region (OAS), not the mirror's deliberate KOR→JPN override. The ISO3-level intermediate behind this file is kept at `data/processed_data/A_5b_ATLAS_regional_dri_share_and_steel_demand_iso3.parquet` (not mirrored to `../ATLAS-Trade`) |
| `A_5d_{REMIND,ATLAS}_income_capped_dri_share_and_steel_demand.parquet` | Parquet | A_5d | A_5b schema with the 5-year CAGRs of `non_dri_steel_demand_mt`, `BF_BOF` and `SCRAP_EAF` capped (2025-2050, both directions) by the historical GEM capacity-growth bounds of the region's World Bank income group (combined, BOF and EAF+IF capacity respectively; bounds in `A_5c_income_cagr_bounds.parquet`). `SCRAP_EAF` is then additionally capped at the REMIND-MFA available scrap of its REMIND region (A_6d `value_mt`, BOF + EAF scrap incl. fabrication scrap, from `income_cagr_cap.scrap_availability_cap.from_year`, default 2025; same cap for every REMIND scenario; trace in `data/processed_data/A_5d_REMIND_income_capped_trajectory/A_5d_scrap_availability_cap_trace.parquet`). Every other column, incl. shares and Totals, is raw REMIND in the REMIND file (the ATLAS file recomputes its shares from the downscaled tonnages). Used by A_11d unless `steel_iq.projection.apply_income_cap` is false |
| `A_6_MFA_fabrication_data.parquet` | Parquet | A_6 | ISO3-level MFA fabrication market data (Mt) |
| `A_6b_MFA_fabrication_data_{REMIND,ATLAS}.parquet` | Parquet | A_6b | Regionally aggregated fabrication data |
| `A_7_CBAM_merged.parquet` | Parquet | A_7 | CBAM CO2 intensities merged with REMIND shares, incl. `Weighted_CO2_intensity` |
| `A_7_CBAM_merged_ATLAS.parquet` | Parquet | A_7 (ATLAS mirror) | Same as above, broadcast to ATLAS regions via the hardcoded `atlas_region_mirror` mapping |
| `A_8_EU_ETS_price_projections.parquet` | Parquet | A_8 | EU ETS carbon price + CBAM free-allocation factor projections, 2023–2050 |
| `A_9b_gsct_supply_curve_params_{REMIND,ATLAS}.parquet` | Parquet | A_9b | GSCT (Global Steel Cost Tracker) grey-steel supply curve parameters |
| `A_10a_trace_supply_curves_selected_fit_{REMIND,ATLAS}.parquet` | Parquet | A_10a | TRACE steel/HBI marginal-cost supply curve, one row per (region, product, year): best of log_linear/sigma_anchored/sigma by R², with parameters and a human-readable `fit_equation` |
| `A_11b_steel_iq_supply_curve_params_{region_type}_{route_group}.parquet` | Parquet | A_11b | Steel-iq grey-steel supply curve, WorldSteel/A_4-anchored: linear/exp/sigma (OLS, all free-fit, no selection — every row is kept), stretched from the Steel-iq quantity axis to WorldSteel production. Pipeline-internal only (not mirrored to ATLAS-Trade, which reads the A_11d selected fit instead); one file per `region_type × {combined,scrap_eaf,fossil_unabated}` |
| `A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet` | Parquet | A_11d | Independent, zero-anchored Steel-iq supply curve: 8 candidate forms (ols/exp/power/sigmoid, free+anchored) fit against the raw (no WorldSteel/A_4 stretch) price ladder, one row per (scenario, region, year) with the winning `selected_fit_model` chosen by a hierarchy-of-preferences rule among the strictly convex, increasing exp/power fits (ols and sigmoid never eligible). Flat single-price ladders have no such fit and get a synthetic `exp_anchored` curve instead, flagged `fit_source="flat_ladder"` (all other rows `"fitted"`): its steepness k = b·x_max is the median ln(y(x_max)/y(0)) of the file's fitted `baseline_2026` baseline-year curves, and its 0 Mt value makes the mean price over [0, x_max] equal the ladder's price; `r_squared`/`rmse` are NaN for these rows. `year="baseline"` for every Steel-iq scenario's current-day curve, or `"2030".."2050"` for each `steel_iq.projection.base_modes` scenario's curve (baseline_2026/baseline_2035 plus the iron-ore-up, coal-up and combined iron+coal commodity-price sensitivities) stretched to REMIND/ATLAS `A_5b` production projections under `remind.default[0]`. Not yet wired into the ATLAS-Trade solver (column names match its `supply_curves.py` registry fields so it's drop-in-ready when that wiring happens) |

The fit_summary counterparts (`A_10a_trace_supply_curves_fit_summary_{REMIND,ATLAS}.parquet` — all six
candidate fits + R², the QA artifact `selected_fit` is chosen from — and, in the same vein,
`A_11d_steel_iq_supply_curve_fit_summary_{region_type}_{route_group}.parquet`, all eight candidate
fits behind `A_11d`'s `selected_fit`) are one of the "couple of stages" exceptions noted above: they
live in `data/processed_data/A_10_trace/` and `data/processed_data/A_11_steel_iq/` locally rather
than `data/model_inputs/`, but A_10a's is still mirrored to `../ATLAS-Trade/data/model_inputs/`
alongside `selected_fit` (A_11d's fit_summary is not mirrored — only its `selected_fit` is).

## Steelmaking capacity levels (reference / validation, not model inputs)

Regional capacity levels from A_5e (GEM) and, outside the pipeline, the OECD series
(`helper/A_5_OECD/`, formerly a pipeline stage). Kept in `data/processed_data/` and not mirrored to
`../ATLAS-Trade`: A_5c reads the GEM rolling-5y growth table next to them, not these levels.

| File | Produced by | Description |
|---|---|---|
| `data/processed_data/A_5_OECD_steel_capacity/OECD_steel_capacity_{REMIND,ATLAS}.parquet` | `helper/A_5_OECD` (not a rule) | OECD crude steelmaking capacity (Mt) by region and year, 2000-2025 (`region`, `technology` = combined, `Year`, `capacity_mt`) |
| `data/processed_data/A_5e_GEM_steel_capacity/A_5e_GEM_steel_capacity_{REMIND,ATLAS}.parquet` | A_5e | GEM year-end steelmaking capacity stock (Mt) by region, technology (`BOF`, `EAF_IF`, `combined`) and year, 1990-2025, rebuilt from unit-level start / removal years; `of_which_mothballed_undated_mt` flags undated mothballed capacity still counted |

## REMIND-MFA available scrap (A_6d, not yet a model input)

Kept in `data/processed_data/A_6d_REMIND-MFA_available_scrap/` and not mirrored to `../ATLAS-Trade`.
With `steel_mfa.region_resolution: H12` (REMIND-MFA data already at REMIND region resolution) only the
`_REMIND` table is written; there is no `_iso3` / `_ATLAS` table.

| File | Produced by | Description |
|---|---|---|
| `A_6d_REMIND-MFA_available_scrap_{iso3,REMIND,ATLAS}.parquet` | A_6d | Per `Time` (1900-2100) and region (Mt): `value_mt` = available scrap for steelmaking = `steel_production_scrap_based_mt`; comparison columns `excess_scrap_mt` (scrap not used in production, excluded from `value_mt`), `eol_scrap_pre_trade_mt` + `eol_scrap_pre_trade_{construction,machinery,products,transport}_mt` (recovered end-of-life scrap before trade) and `eol_scrap_post_trade_mt` (end-of-life scrap after trade, entering the scrap pool). The iso3 file also has `Region` (ISO3) and `region_atlas` |

Note: the REMIND-MFA `scrap_pool__steel_production_scrap_based` flow includes new scrap from forming/manufacturing,
not just end-of-life scrap, so `value_mt` is larger than the end-of-life columns (see `docs/workflow.md`, Stage A_6).

## Residual-outlier flags (side report, not model inputs)

After the A_3d2 correction pass (manual overrides + automated p_ratio_t/p_ratio_c cross-country
correction, see [Workflow](workflow.md#stage-a_3-transport-costs)), two side-report stages flag
rows/cells that **still** exceed `p_ratio_t > 100 AND p_ratio_c > 100 AND v_raw > 500kUSD AND
q_raw > 1000 tonnes` after correction — for manual follow-up only. Neither output is read by any
downstream stage or mirrored to `../ATLAS-Trade`.

| File | Produced by | Description |
|---|---|---|
| `data/processed_data/A_3e1_residual_outliers/A_3e1_residual_outliers_HS{hs}.parquet` | A_3e1 | HS6-level residual outliers still flagged after correction, one file per HS chapter |
| `data/processed_data/A_3f1_residual_outliers/A_3f1_residual_outliers_{region_type}.parquet` | A_3f1 | Region-aggregate-level residual outliers, one file per `region_type` |

## Supporting visual outputs (`data/data_visualisation/`)

| File | Produced by |
|---|---|
| `A_9a_gsct/A_9c_gsct_supply_curves_{REMIND,ATLAS}_plots.pdf` | A_9c |
| `A_10_trace/A_10b_trace_supply_curves_plots_{REMIND,ATLAS}.pdf` | A_10b |
| `A_11a_steel_iq/A_11c_steel_iq_supply_curves_{region_type}_{route_group}_plots/` (one PDF per Steel-iq scenario/mode) | A_11c |

These are QA plots, not model inputs — they aren't mirrored into `../ATLAS-Trade`.

## Format summary

- **Parquet** — the primary format for essentially all tabular model inputs (fast, compressed,
  columnar; read via `pandas`/`pyarrow`/`fastparquet`).
- **CSV + JSON** — used only for the region-mapping outputs (A_1, A_1b) and one legacy GSCT CSV
  (`gsct_grey_steel_supply_curves.csv`).
- **PDF** — visualisation-only outputs (GSCT and TRACE supply curve plots).

No GDX or RData outputs are produced by this repo — any GAMS/R modelling that consumes these
files happens downstream, in [pik-piam/ATLAS-Trade](https://github.com/pik-piam/ATLAS-Trade/).
