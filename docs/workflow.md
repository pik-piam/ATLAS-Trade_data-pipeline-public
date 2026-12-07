# Snakemake Workflow

The entire pipeline is defined in a single root-level [`Snakefile`](https://github.com/pik-piam/ATLAS-Trade_data-pipeline/blob/main/Snakefile)
(~1200 lines) configured by [`config.yaml`](https://github.com/pik-piam/ATLAS-Trade_data-pipeline/blob/main/config.yaml).
There is no `rules/*.smk` split — every rule lives in that one file, grouped into stages `A_1`
through `A_10b`.

This page supersedes the older `SNAKEMAKE_GUIDE.md` / `SNAKEMAKE_QUICK_REF.md` (kept for history
under [Archive](archive/snakemake_guide.md)), which predate the OECD transport-cost track and
stages A_9/A_10.

## How rules are executed

Every rule's `shell:` directive invokes a thin wrapper script through pixi:

```
pixi run python scripts/run_XXX.py <args...> > logs/<rule>.log 2>&1
```

So **pixi must be installed and working** — see [Installation](installation.md). Each rule logs
to its own file under `logs/`.

## `config.yaml` at a glance

`config.yaml` is the single source of truth for all tunable parameters; changing it never
requires touching the `Snakefile`. Top-level sections:

| Section | Purpose |
|---|---|
| `paths` | Base data directory locations (resolved relative to repo root by `src/utils.py`) |
| `years` | `start`/`end`/`base` year range and the constant-USD target year |
| `transport_years`, `transport_year_mapping` | Years UNCTAD/OECD transport data actually cover (2016–2021), and how out-of-range BACI years map onto them |
| `tariff_years`, `tariff_year_mapping` | Same idea for BACI tariff (MAcMap-HS6) years |
| `region_types`, `region_mappings`, `additional_region_columns` | The two parallel regional aggregation schemes (`REMIND`, `ATLAS`) and which columns each uses |
| `atlas_region_mirror` | A_5b/A_7-only, hardcoded, simplified ATLAS→REMIND region mapping (27 ATLAS codes, one REMIND parent each) used to broadcast REMIND-region shares/intensities down to ATLAS regions; deliberately overrides `KOR`→`JPN` instead of the standard `OAS` |
| `unctad` | UNCTAD-specific filtering parameters, HS-code allowlists, excluded UN M49 aggregate codes |
| `hs_chapters` | HS2 chapters processed end-to-end: `[26, 72, 73]` (iron ore, iron & steel, steel articles) |
| `outlier_correction`, `outlier_correction_cross_country_A3d`, `outlier_correction_cross_country_A3e` | Thresholds for the A_3d2/A_3e2 correction pass: materiality floor, reference window, min history years, and the p_ratio_t/p_ratio_c dual-confirmation cross-country thresholds |
| `residual_outlier_scan_A3e`, `residual_outlier_scan_A3f` | Fixed p_ratio_t/p_ratio_c/materiality thresholds for the A_3e1/A_3f1 side-report residual-outlier scans (run after correction, never auto-applied) |
| `worldsteel_products`, `worldsteel_composites`, `worldsteel_trade_composites`, `hs_to_worldsteel_map`, `hs_to_worldsteel_trade_map` | HS6 → WorldSteel product-category mapping and composite/aggregate category definitions used by the categorisation stage (A_3e) |
| `p_hierarchy`, `p_category_names` | Product category hierarchy for downstream regression/analysis |
| `trace` | TRACE input directory and year fallback logic |
| `gsct` | GSCT input file and supply-curve parameters |
| `remind` | REMIND scenario list, input directory, share-calculation variables |
| `mfa` | MFA fabrication market input file |
| `cbam`, `ets` | CBAM CO2-intensity and EU ETS price-projection input files, technologies, year range, bounds |
| `max_threads`, `log_dir`, `resources` | Execution/performance settings |

`config/definitions.py` is the **pre-`config.yaml`** Python configuration. It's nominally
superseded, but still actively imported (not just as a fallback) by the `A_1`/`A_1b` region
scripts and the UNCTAD side of the transport-cost track — see
[Code Structure](code_structure.md#configdefinitionspy) for the current list.
`config.yaml` is authoritative for anything you change going forward, but
double-check `definitions.py` isn't also defining the same value for the stage you're touching.

## Pipeline DAG (structural overview)

```mermaid
flowchart TD
    A1[A_1 region_mapping] --> A1b[A_1b combined REMIND+ATLAS mapping]

    A1b --> A2[A_2 BACI filtering<br/>×year ×HS chapter]
    A1b --> A2b[A_2b BACI tariffs filtering<br/>×tariff_year ×HS chapter]
    A2 --> A2c[A_2c BACI+tariffs merge]
    A2b --> A2c

    A3a_u[A_3a UNCTAD raw filtering] --> A3b_u[A_3b UNCTAD steel filtering]
    A3b_u --> A3c_u[A_3c UNCTAD regional aggregation]

    A3a_o[A_3a OECD bulk filtering] --> A3b_o[A_3b OECD steel filtering]
    A3b_o --> A3c_o[A_3c OECD regional aggregation]

    A2c --> A3d[A_3d BACI + UNCTAD + OECD merge]
    A3b_u --> A3d
    A3c_u --> A3d
    A3b_o --> A3d
    A3c_o --> A3d

    A3d --> A3d2[A_3d2 cross-country correction<br/>+ manual-review CSV ×HS chapter]
    A3d2 --> A3e[A_3e categorisation]
    A3e --> A3f[A_3f regional aggregation<br/>per region_type → model_inputs]
    A3e --> A3e1[A_3e1 residual-outlier scan<br/>side report ×HS chapter]
    A3f --> A3f1[A_3f1 residual-outlier scan<br/>side report ×region_type]
    A3d2 --> A3h[A_3h export product-mix index<br/>per region_type → model_inputs]

    A1b --> A4a[A_4a WorldSteel per-category]
    A4a --> A4b[A_4b WorldSteel regional agg → model_inputs]

    A1 --> A8[A_8 EU ETS + CBAM factor → model_inputs]

    A5a[A_5a REMIND per-scenario shares<br/>×4 scenarios] --> A5b[A_5b REMIND regional agg → model_inputs]
    A5b --> A5bAtlas[A_5b ATLAS regional agg → model_inputs]
    A5b --> A7[A_7 CBAM CO2-intensity merge → model_inputs]
    A7 --> A7Atlas[A_7 ATLAS mirror → model_inputs]

    A1b --> A6[A_6 MFA fabrication → model_inputs]
    A6 --> A6b[A_6b MFA regional agg → model_inputs]
    A1b --> A6d[A_6d REMIND-MFA available scrap → processed_data]
    A6 --> A5bAtlas

    A1b --> A9a[A_9a GSCT csv]
    A9a --> A9b[A_9b GSCT supply curves]
    A4b --> A9b
    A9b --> A9c[A_9c GSCT plots]

    A1b --> A10a_r[A_10a TRACE REMIND]
    A1b --> A10a_a[A_10a TRACE ATLAS]
    A10a_r --> A10b_r[A_10b TRACE REMIND plots]
    A10a_a --> A10b_a[A_10b TRACE ATLAS plots]
```

Key structural points:

- Two transport-cost tracks (**UNCTAD** and **OECD ITIC**) run independently and converge only at
  `a_3d_baci_unctad_merge`, which keeps both as separate columns rather than picking one.
- `A_3d2` sits between `A_3d` and `A_3e` as the sole production correction pass (manual overrides
  + automated p_ratio_t/p_ratio_c cross-country correction). `A_3e1`/`A_3f1` are side-report-only
  branches downstream of `A_3e`/`A_3f` — they read production output and flag residual outliers,
  but never feed back into the pipeline.
- Nearly every branch depends on the combined region mapping from `A_1b`.
- `A_2`/`A_3` (trade + transport), `A_4` (production), `A_5`–`A_8` (REMIND/MFA/CBAM/ETS), and
  `A_9`/`A_10` (supply curves) are largely independent branches that Snakemake can run in
  parallel with `--cores all`.
- `A_9` and `A_10` are the newest additions and are **not** covered by the archived legacy guide.

## Stage-by-stage reference

### Stage A_1 — Region mapping

| Rule | Inputs | Outputs |
|---|---|---|
| `a_1_region_mapping` | none (uses `config/definitions.py`) | `data/processed_data/Remind_H12_unm49_iso3_region_mapping.{csv,json}` |
| `a_1b_region_mapping_atlas` | A_1 CSV | `data/processed_data/Combined_REMIND_ATLAS_unm49_iso3_region_mapping.{csv,json}` (adds `ATLAS_CODE`) |

`a_1b` is the mapping nearly all downstream rules actually consume.

### Stage A_2 — BACI trade & tariffs {#stage-a_2-baci}

Parallelised over `year × hs_chapter` (~30 years × 3 chapters = up to 90 files per rule).

| Rule | Inputs | Outputs |
|---|---|---|
| `a_2_baci_filtering` | raw `BACI_HS96_Y{year}_V202601.csv`, region map | `A_2a_BACI_steel_trade/…HS{hs}_Y{year}.parquet` |
| `a_2b_tariffs_filtering` | raw `mmhs6_{year}.csv` (tariff years only), region map | `A_2b_BACI_tariffs_steel/…HS{hs}_Y{year}.parquet` |
| `a_2c_baci_tariffs_merge` | A_2a output + nearest available A_2b output (via `get_tariff_year()`) | `A_2c_BACI_trade_with_tariffs/…HS{hs}_Y{year}.parquet` |

### Stage A_3 — Transport costs (UNCTAD + OECD merge/categorise/aggregate) {#stage-a_3-transport-costs}

| Rule | Inputs | Outputs |
|---|---|---|
| `a_3a_unctad_filtering` | none (raw UNCTAD archives) | `data/raw_data/UNCTAD_Transport_Costs/filtered_transport_costs_{year}.csv` for 2016–2021 (cached, won't re-run if present) |
| `a_3b_unctad_steel_filtering` | A_3a output (`ancient()` — static reference data) | `A_3b_UNCTAD_trans_costs_fltrd/…HS{hs}_Y{year}.parquet` |
| `a_3c_unctad_aggregation` | A_3b output | `A_3c_UNCTAD_reg_trans_costs/…HS{hs}_Y{year}.parquet` — also produces a constant-2017-USD `"Per-unit freight rate (US$/kg)_CONST_2017"` column that is a **dead end**: `a_3d_baci_unctad_merge`'s backfill only carries the ad-valorem columns forward, so it never reaches A_3e/A_3f/model_inputs. If revived, needs a fixed-year `EUR_CONST_2017` counterpart, not a per-row conversion (see notes in A_3c_UNCTAD_aggregation.py / A_3d__BACI_transport_merge_processing.py) |
| `a_3a_oecd_filtering_bulk` | `OECD_ITIC2026_bulkfile.csv` | `A_3a_OECD_bulk_fltrd/A_3a_OECD_filtered_hs_codes.parquet` |
| `a_3b_oecd_steel_filtering` | A_3a_OECD output | `A_3b_OECD_trans_costs_fltrd/…HS{hs}_Y{year}.parquet` |
| `a_3c_oecd_aggregation` | A_3b_OECD output | `A_3c_OECD_reg_trans_costs/…HS{hs}_Y{year}.parquet` |
| `a_3d_baci_unctad_merge` | A_2c + A_3b/A_3c (both UNCTAD and OECD, transport-year-mapped via `get_transport_year()`) | `A_3d_merged_trade/…HS{hs}_Y{year}.parquet` — keeps **both** transport-cost sources as separate columns. As a side effect (not a declared rule output — see below), also scaffolds an empty, header-only `A_3d1_manually_reviewed/A_3d1_manual_reviewed_outliers_HS{hs}.csv` the first time a chapter is processed, via `ensure_review_csv_exists()` in `A_3d1_manual_review_correction.py`, so a brand-new HS chapter doesn't need one hand-created up front |
| `a_3d2_cross_country_correction` | A_3d output (all years, one HS chapter) + that chapter's manual-review CSV (`A_3d1_manually_reviewed/A_3d1_manual_reviewed_outliers_HS{hs}.csv`, a genuine rule input) | `A_3d2_cross_country_corrected_trade/…HS{hs}_Y{year}.parquet` + `A_3d2_cross_country_audit_log_HS{hs}.parquet` — **the production correction pass**: applies hand-curated manual overrides in-memory, then the p_ratio_t/p_ratio_c dual-confirmation cross-country correction. Editing the review CSV invalidates that chapter's entire downstream chain (A_3e → A_3f → A_3e1/A_3f1). The CSV is deliberately never a Snakemake rule *output* anywhere in the pipeline — only ever a rule *input* here — since Snakemake deletes a rule's declared outputs before re-running it, which would risk wiping out hand-curated review rows |
| `a_3e_categorisation` | A_3d2-corrected output (not raw A_3d) | `A_3e_categorised_trade/…HS{hs}_Y{year}.parquet` — assigns WorldSteel product categories |
| `a_3f_regional_aggregation` | all 90 A_3e files | `data/model_inputs/A_3f_categorised_regional_bilateral_trade_and_transport_costs_{region_type}.parquet`, one per `region_types` entry |
| `a_3h_export_mix_index` | all years of A_3d2 output for `export_mix_index.hs_chapters` (default 72) | `data/model_inputs/A_3h_export_mix_index_{region_type}.parquet` (+ copy in `../ATLAS-Trade`) — per (year, exporter region) product-mix vs within-product price split of the HS72_core export unit value (shift-share at HS6 and category level, plus exporter × HS6 × importer fixed-effects regression); settings in config.yaml's `export_mix_index` section |
| `a_3e1_residual_outlier_scan` | all years of A_3e output for one HS chapter | `A_3e1_residual_outliers/A_3e1_residual_outliers_HS{hs}.parquet` — **side report only**; flags rows still exceeding p_ratio_t/p_ratio_c/materiality thresholds after correction, never writes back to A_3e |
| `a_3f1_residual_outlier_scan` | A_3f output, one region_type | `A_3f1_residual_outliers/A_3f1_residual_outliers_{region_type}.parquet` — same side-report scan at regional-aggregate level, never writes back to `data/model_inputs/` |

### Stage A_4 — WorldSteel production

| Rule | Inputs | Outputs |
|---|---|---|
| `a_4_worldsteel_iso3_by_category` | `World_Steel/{category}_2023-10-23.xlsx`, region map (parallel by `ws_product_categories`) | `A_4_steel_production_iso3/…{category}.parquet` |
| `a_4_worldsteel_regional_aggregation` | all category files from above | `data/model_inputs/A_4_steel_production_categorised_region_{region_type}.parquet` |

### Stage A_5 — REMIND steel demand

| Rule | Inputs | Outputs |
|---|---|---|
| `a_5a_remind_shares` | `REMIND_generic_SSP2-{scenario}-AMT.mif` (parallel by `remind.scenarios`) | `A_5a_REMIND_steel_data/A_5a_steel_data_{scenario}.parquet` (DRI/SCRAP/BF-BOF shares) |
| `a_5b_remind_regional_aggregation` | all scenario files | `data/model_inputs/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet` — carries A_5a's full per-technology output through (not just the shares/total), plus derived `DRI_plus_BF_BOF_Share` |
| `a_5b_atlas_regional_aggregation` | A_5b REMIND output, A_6 MFA output | `data/model_inputs/A_5b_ATLAS_regional_dri_share_and_steel_demand.parquet` — full ATLAS-region counterpart of the REMIND table above (tonnage + shares), downscaled from REMIND regional production using ISO3-level MFA fabrication-demand shares as weights, computed per ISO3 against its *true* REMIND parent — correctly handles the 4 ATLAS regions that straddle two REMIND regions. Replaces the previous pragmatic `atlas_region_mirror.mapping` broadcast (still used by `a_7_atlas_mirror`); notably, Korea (KOR) is weighted against its true REMIND region (OAS) rather than the mirror's deliberate KOR→JPN override — see the module docstring and `config.yaml`'s `atlas_region_mirror` section if that override is ever wanted here again. Also writes `data/processed_data/A_5b_ATLAS_regional_dri_share_and_steel_demand_iso3.parquet` (ISO3-level intermediate, not mirrored externally) |
| `a_5e_gem_units`, `a_5e_gem_capacity_iso3`, `a_5e_gem_capacity_regional` | GEM steel-unit and plant-level workbooks (`gem_capacity.*`) | Unit table with per-unit start / removal year (`A_5e_GEM_steel_units.parquet`) and a log of dropped / fallback / undated units; year-end capacity stock 1990-2025 per technology (BOF, EAF_IF, combined) at ISO3 level and per region type (`A_5e_GEM_steel_capacity_{REMIND,ATLAS}.parquet`) with yearly and rolling-5y growth tables, all in processed_data. Statuses, removal rules and fallbacks: module docstring of `A_5e_GEM_steel_capacity.py` |
| `a_5c_income_cagr_bounds` | GEM rolling-5y growth (REMIND regions), `f_gdp.cs3r`, `st_population.cs4r` | `A_5c_capacity_cagr_history.parquet` (every window with its income band at the base year) and `A_5c_income_cagr_bounds.parquet` (min / max growth per source, technology and income band; `income_cagr_cap` in `config.yaml`) |
| `a_5d_remind_income_capped_trajectory`, `a_5d_atlas_income_capped_trajectory` | A_5b output, A_5c bounds, A_6d REMIND available scrap | `data/model_inputs/A_5d_{REMIND,ATLAS}_income_capped_dri_share_and_steel_demand.parquet` — A_5b schema with the 5-year CAGRs of `non_dri_steel_demand_mt` (GEM combined bounds), `BF_BOF` (GEM BOF) and `SCRAP_EAF` (GEM EAF+IF) capped per income group, 2025-2050; afterwards `SCRAP_EAF` is additionally capped at REMIND-MFA available scrap (A_6d `value_mt` = BOF + EAF scrap, years >= `income_cagr_cap.scrap_availability_cap.from_year`, default 2025); consumed by A_11d (`steel_iq.projection.apply_income_cap`); capping traces in `A_5d_capping_trace.parquet` and `A_5d_scrap_availability_cap_trace.parquet` |

**OECD steelmaking capacity (outside the pipeline).** The OECD crude steelmaking capacity series
(dataflow `DSD_STEEL_CAPACITY@DF_CRUDE_STEEL`, raw file `oecd_capacity.file` in `config.yaml`, combined
technology only) used to be a pipeline stage plus a GEM-vs-OECD validation rule. It does not feed the caps, so
it now lives in `helper/A_5_OECD/` (local, not part of the Snakemake workflow; see its README).
`pixi run python helper/A_5_OECD/run_oecd_capacity.py` rebuilds the OECD ISO3 / regional / growth
tables in `data/processed_data/A_5_OECD_steel_capacity/` and the GEM-vs-OECD table; `--with-bounds`
also writes A_5c history / bounds with OECD added as a comparison source (`*_with_OECD.parquet`, OECD
rows flagged `used_for_cap = False`), via `build_income_cagr_bounds(..., extra_rolling_files=...)`.
OECD could serve as an alternative or cross-check for the `combined` caps, but not for BF_BOF / SCRAP_EAF,
which need the BOF / EAF_IF split only GEM has.

### Stage A_6 — MFA fabrication data

| Rule | Inputs | Outputs |
|---|---|---|
| `a_6_mfa_fabrication` | `mfa.input_file`, region map | `data/model_inputs/A_6_MFA_fabrication_data.parquet` (t → Mt conversion) |
| `a_6b_mfa_fabrication_regional_aggregation` | A_6 output (parallel by `region_types`) | `data/model_inputs/A_6b_MFA_fabrication_data_{region_type}.parquet` |
| `a_6d_remind_mfa_available_scrap` | `REMIND_MFA/steel/scrap_pool__{steel_production_scrap_based,excess_scrap}.csv`, `eol_management__scrap_market.csv`, `scrap_market__scrap_pool.csv`, region map | `data/processed_data/A_6d_REMIND-MFA_available_scrap/A_6d_REMIND-MFA_available_scrap_{iso3,REMIND,ATLAS}.parquet` — available scrap for steelmaking `value_mt` = scrap-based steel production input (Mt), plus comparison columns; with `steel_mfa.region_resolution: H12` only `_REMIND` |

**Scrap flows in REMIND-MFA (A_6d).** Recovered end-of-life scrap (`eol_management__scrap_market`, per
End Use) enters the `scrap_market`, where scrap is traded. The `scrap_market` feeds the `scrap_pool`
(`scrap_market__scrap_pool`, end-of-life scrap after trade), which also receives **new scrap from forming
and manufacturing** (`forming__scrap_pool`, `manufacturing__scrap_pool`). The pool is split into
`scrap_pool__steel_production_scrap_based` (all scrap used in steelmaking; REMIND-MFA no longer splits it
into BOF and EAF) and `scrap_pool__excess_scrap` (scrap *not* used in further production). `value_mt` is
the scrap-based production input. It exceeds the end-of-life flows by the amount of new scrap. Excess scrap
is kept as a separate column (`excess_scrap_mt`) and excluded from `value_mt`. The end-of-life flows are
carried along for comparison only.

### Stage A_7 — CBAM CO2 intensity merge

| Rule | Inputs | Outputs |
|---|---|---|
| `a_7_cbam_processing` | `cbam.co2_intensities_file`, A_5b output | `data/model_inputs/A_7_CBAM_merged.parquet` — REGION × Year × Scenario CO2 intensities, shares, and `Weighted_CO2_intensity` |
| `a_7_atlas_mirror` | A_7 output | `data/model_inputs/A_7_CBAM_merged_ATLAS.parquet` — pragmatic ATLAS-region mirror, broadcasting each REMIND region's full row to its ATLAS children via the hardcoded `atlas_region_mirror.mapping` (config.yaml) |

### Stage A_8 — EU ETS price projections

| Rule | Inputs | Outputs |
|---|---|---|
| `a_8_ets_price_projections` | `ets.price_projections_file`, `ets.cbam_factor_file`, A_1's region map | `data/model_inputs/A_8_EU_ETS_price_projections.parquet` — Region × year × Bound × CO2_price × cbam_factor, filtered to 2023–2050 |

### Stage A_9 — GSCT (Global Steel Cost Tracker) supply curves

| Rule | Inputs | Outputs |
|---|---|---|
| `a_9a_create_gsct_csv` | `gsct.input_excel`, region map | `A_9a_gsct/gsct_grey_steel_supply_curves.csv` |
| `a_9b_gsct_supply_curves` | A_9a CSV + A_4b WorldSteel regional output (parallel by `region_types`) | `A_9a_gsct/A_9b_gsct_supply_curve_points_{region_type}.parquet`, `data/model_inputs/A_9b_gsct_supply_curve_params_{region_type}.parquet` |
| `a_9c_gsct_supply_curves_plots` | A_9b points + params | `data/data_visualisation/A_9a_gsct/A_9c_gsct_supply_curves_{region_type}_plots.pdf` |

### Stage A_10 — TRACE supply curves

`a_10a_process_trace_supply` is a single rule parameterized by `region_type` (REMIND/ATLAS),
mirroring the `a_11a_merge_steel_iq_supply_curves` pattern: both region types now share the same
TRACE export format (one `<region_code>_marginal_cost_<product>.csv` file per target region, so no
many-to-one aggregation is needed for either). Both region types also share the same fitting logic,
column schema, and product coverage (steel/hbi/combined, fit as cost-vs-supply) for their aggregated
and fit_summary outputs, differing only in their region-id column (`REMIND_region` vs
`region_atlas`) and the underlying fitted numbers. `a_10b` plotting stays as two separate rules
(one per region type), since region counts and titles differ, but both follow the same structure.

| Rule | Inputs | Outputs |
|---|---|---|
| `a_10a_process_trace_supply` (×`region_type`) | region map, `trace.input_dir` | `A_10_trace/A_10a_trace_supply_curves_{tidy,aggregated,fit_summary}_{region_type}.parquet`, `data/model_inputs/A_10a_trace_supply_curves_selected_fit_{region_type}.parquet` |
| `a_10b_plot_trace_supply_REMIND` | aggregated + fit REMIND parquet | `data/data_visualisation/A_10_trace/A_10b_trace_supply_curves_plots_REMIND.pdf` |
| `a_10b_plot_trace_supply_ATLAS` | aggregated + fit ATLAS parquet | `data/data_visualisation/A_10_trace/A_10b_trace_supply_curves_plots_ATLAS.pdf` |

### Stage A_11 — Steel-iq supply curves

Parameterized by `region_type` (REMIND/ATLAS) × `route_group` (`combined`/`scrap_eaf`/
`fossil_unabated`, from `steel_iq.route_groups`). `a_11a` discovers every Steel-iq scenario/mode
present under `steel_iq.input_dir` from the folder layout itself (no config-maintained scenario
list), merges them into one CSV per (region_type, route_group), and both `a_11b`/`a_11d` fit every
discovered mode from that single merged file in one run.

`a_11b` and `a_11d` are two **independent** fitting methodologies over the same merged input, not
a pipeline (`a_11d` does not read `a_11b`'s output): `a_11b` is the original WorldSteel/A_4-anchored
fit (linear/exp/sigma, all free, no selection) and is the one currently live-wired into the
ATLAS-Trade GAMS solver's `"steel_iq"` grey-supply source. `a_11d` is a separate, zero-anchored
methodology (8 candidate forms fitted, best fit selected by a hierarchy of preferences among
the strictly convex, increasing exp/power forms only -- flat single-price ladders, which have
no such fit, get a synthetic exp curve with the file's median steepness instead -- plus REMIND/ATLAS
future-year projected curves stretched to `remind.default[0]`-scenario `A_5b` production) — see
`helper/steel_iq_zero_anchor_2026/README.md` (gitignored) for the full derivation. Not yet wired
into the solver; see [Outputs](outputs.md) for the column-naming rationale.

| Rule | Inputs | Outputs |
|---|---|---|
| `a_11a_merge_steel_iq_supply_curves` (×`region_type`×`route_group`) | `steel_iq.input_dir` (all discovered scenario/mode folders) | `A_11a_steel_iq/A_11a_steel_iq_supply_curves_{region_type}_{route_group}.csv` |
| `a_11b_steel_iq_supply_curves` (×`region_type`×`route_group`) | A_11a CSV, A_4b WorldSteel regional output | `A_11a_steel_iq/A_11b_steel_iq_supply_curve_points_{region_type}_{route_group}.parquet`, `data/model_inputs/A_11b_steel_iq_supply_curve_params_{region_type}_{route_group}.parquet` |
| `a_11c_steel_iq_supply_curves_plots` (×`region_type`×`route_group`) | A_11b points + params | `data/data_visualisation/A_11a_steel_iq/A_11c_steel_iq_supply_curves_{region_type}_{route_group}_plots/` (one PDF per mode) |
| `a_11d_steel_iq_supply_curve_selection` (×`region_type`×`route_group`) | A_11a CSV, region-type-appropriate `A_5b_{REMIND,ATLAS}_regional_dri_share_and_steel_demand.parquet` | `A_11_steel_iq/A_11d_steel_iq_supply_curve_fit_summary_{region_type}_{route_group}.parquet`, `data/model_inputs/A_11d_steel_iq_supply_curve_selected_fit_{region_type}_{route_group}.parquet` |

### Utility rules

| Rule | Purpose |
|---|---|
| `all` | Terminal target aggregating every stage's final output (both local and `../ATLAS-Trade` copies) |
| `clean` | Removes `data/processed_data/*`, `data/model_inputs/*`, `logs/` |
| `clean_logs` | Removes `logs/` only |
| `dag` | Runs `snakemake --dag \| dot -Tpng > workflow_dag.png` |

## Common commands

The `[tool.pixi.tasks]` shortcuts (`pixi run dry-run`, `pixi run run`, etc. — see
[Installation](installation.md#pixi-tasks)) cover the common cases. For anything else, invoke
Snakemake directly — as `python -m snakemake` rather than the bare `snakemake` exe, since the
pip-installed exe launcher can hit an "Access is denied" error from AV/EDR software on some
Windows machines right after install:

```powershell
# Dry run — see what would execute
pixi run python -m snakemake --dry-run

# Run everything
pixi run python -m snakemake --cores all

# Run one rule (wildcarded rules run ALL wildcard combinations, e.g. all year×HS files)
pixi run python -m snakemake a_1_region_mapping --cores 1
pixi run python -m snakemake a_3f_regional_aggregation --cores 1

# Run for a specific fully-expanded output path (needed for wildcard rules you want to target narrowly)
pixi run python -m snakemake data/processed_data/A_2a_BACI_steel_trade/A_2a_BACI_steel_trade_iso3_HS72_Y2020.parquet --cores 1

# Unlock after an interrupted run
pixi run python -m snakemake --unlock

# Visualize
pixi run python -m snakemake --dag | dot -Tpng > workflow_dag.png
pixi run python -m snakemake --rulegraph | dot -Tpng > workflow_rules.png

# Clean and start fresh
pixi run python -m snakemake clean
```

!!! tip "Wildcarded rules"
    Almost every rule in this workflow has `{year}`/`{hs}`/`{region_type}`/`{scenario}`/`{category}`
    wildcards. Invoking a rule by name (e.g. `snakemake a_2_baci_filtering`) runs it for **every**
    wildcard combination Snakemake can resolve — there's no way to target "just one year" by rule
    name alone; you must supply the fully-expanded output file path instead.

## Known issues

!!! bug "Input path typo in `a_3b_oecd_steel_filtering`"
    The rule's `input.oecd_filtered` reads
    `data/processepid_data/A_3a_OECD_bulk_fltrd/A_3a_OECD_filtered_hs_codes.parquet` — note
    `processepid_data` instead of `processed_data`. This means the rule currently cannot locate
    its upstream A_3a_OECD output as declared; check the current `Snakefile` before relying on the
    OECD track, or fix the typo locally.

!!! note "Legacy DVC pipeline"
    `dvc.yaml` / `dvc.lock` / `.dvc/` are a **predecessor** pipeline (stages A_1 through
    roughly A_4) that has been superseded by this Snakemake workflow. `.dvc/config` has no remote
    configured, so DVC is not actively used to pull data in this checkout. A_9/A_10 and the OECD
    transport track exist only in Snakemake, not in the old DVC pipeline.
