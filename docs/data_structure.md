# Data Structure

```
data/
├── raw_data/            # External inputs you must obtain — see Data Sources. Gitignored.
├── processed_data/      # Intermediate pipeline outputs. Gitignored.
├── model_inputs/        # Final outputs consumed by the ATLAS-Trade model. Tracked in git.
├── data_visualisation/   # Generated PDF plots (GSCT, TRACE). Gitignored.
└── old_data/             # Legacy/superseded outputs kept for reference. Gitignored.
```

The full ignore list lives in `.gitignore`:

```
data/raw_data/
data/processed_data/
data/old_data/
data/data_visualisation/
```

`data/model_inputs/` is **not** ignored — it's the one data directory expected to be tracked so
the pipeline's deliverables are visible in the repo. Confirmed: these Parquet/CSV/PDF files
(up to ~8 MB each) are committed as plain git blobs, deliberately — this is not DVC-managed (the
repo previously had a `dvc.yaml`/`dvc.lock` setup from an earlier version of the pipeline; it was
removed as stale and unrelated to the current Snakemake workflow, and was never wired up for
`model_inputs/` specifically). At the current repo size (`.git` in the tens of MB) plain git is
fine; if `model_inputs/` grows substantially, revisit with Git LFS.

## `data/raw_data/` — what's inside

See [Data Sources](data_sources.md) for the authoritative list of what needs to be placed here
and where to get it. Notable subfolders:

| Folder                                            | Contents                                                                                                                                                                                                                                              |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `BACI_HS96_V202601/`                            | CEPII BACI trade CSVs, one per year:`BACI_HS96_Y{year}_V202601.csv`                                                                                                                                                                                 |
| `BACI_mmhs6/`                                   | CEPII MAcMap-HS6 tariff data:`mmhs6_{year}.csv`, `countries.csv`                                                                                                                                                                                  |
| `World_Steel/`                                  | WorldSteel Excel exports:`P05_bof_2023-10-23.xlsx`, `T01_exports_finished-2023-10-23.xlsx`, etc.                                                                                                                                                  |
| `REMIND_steel_demands/`                         | REMIND`.mif` scenario files, region-mapping CSV                                                                                                                                                                                |
| `REMIND_MFA/`                                   | `steel/`: MFA manufacturing-demand CSV `steel_market__manufacturing.csv` (A_6); scrap flows `scrap_pool__{steel_production_scrap_based,excess_scrap}.csv` (incl. forming/manufacturing scrap, not only end-of-life), `eol_management__scrap_market.csv`, `scrap_market__scrap_pool.csv` (A_6d). `plastics/` (A_4c/A_6c). Folder from `config/paths.py` `MFA_INPUT_DIRECTORY` |
| `gsct/`                                         | `GSCT_March_2022.xlsx`, plus a cached `gsct_grey_steel_supply_curves.csv`                                                                                                                                                                         |
| `TRACE_supply_curves_steel_hbi/{ATLAS,REMIND}/` | Per-region, per-year marginal-cost CSV/PDF pairs                                                                                                                                                                                                      |
| `Temporary_Trade_Barriers_Database/`            | Global antidumping/countervailing/safeguard measure Excel files                                                                                                                                                                                       |
| `CBAM_data/`                                    | CBAM/ETS input files:`CO2_steel_intensities_CBAM_benchmarks.{csv,xlsx}`, `EU-ETS-price_projections.xlsx`, `free-allocations-cbam-factor.xlsx` (consumed by A_7/A_8; paths set via `cbam.co2_intensities_file` / `ets.*` in `config.yaml`) |
| `UNCTAD_Transport_Costs/`                       | Raw UNCTAD transport-cost archives (`US_TransportCosts_<year><year>.csv.7z`) plus the cached, A_3a-filtered `filtered_transport_costs_{year}.csv` re-read on subsequent runs — both read/written directly by `A_3a_UNCTAD_filtering.py` (hardcoded path, not passed via Snakemake `input:`/`output:` args) |

Plus loose files directly under `raw_data/`: the region-mapping reference files
`regionmappingH12.csv` and `regionmapping_ATLAS28_REMIND12.csv` (required by A_1/A_1b — see
[Data Sources](data_sources.md#region-mapping-inputs)), historical WorldSteel production
spreadsheets, and OECD's International Transport and Insurance Costs database
`OECD_ITIC2026_bulkfile.csv`.

## `data/processed_data/` — intermediate outputs

Organised into one subfolder per stage, mirroring the stage naming used in
[Snakemake Workflow](workflow.md), e.g.:

```
processed_data/
├── A_2a_BACI_steel_trade/
│   └── A_2a_BACI_steel_trade_iso3_HS72_Y2020.parquet
├── A_2c_BACI_trade_with_tariffs/
├── A_3b_UNCTAD_trans_costs_fltrd/
├── A_3c_UNCTAD_reg_trans_costs/
├── A_3b_OECD_trans_costs_fltrd/
├── A_3c_OECD_reg_trans_costs/
├── A_3d_merged_trade/
├── A_3e_categorised_trade/
├── A_4_steel_production_iso3/
├── A_5a_REMIND_steel_data/
├── A_9a_gsct/
└── A_10_trace/
```

Plus a few standalone files at the top level: `Remind_H12_unm49_iso3_region_mapping.{csv,json}`,
`Combined_REMIND_ATLAS_unm49_iso3_region_mapping.{csv,json}` (the A_1/A_1b region mapping outputs
consumed by nearly every downstream rule).

## Naming convention

Most per-year/per-HS-chapter intermediate files follow:

```
<StageID>_<description>_iso3_HS<chapter>_Y<year>.parquet
```

e.g. `A_2a_BACI_steel_trade_iso3_HS72_Y2020.parquet` — HS chapter 72 (iron & steel), year 2020.
With `hs_chapters: [26, 72, 73]` and up to ~30 available BACI years, most `A_2`/`A_3` stages
produce **up to 90 files** (3 chapters × 30 years) before being combined in stage A_3f.

## `data/model_inputs/` — final deliverables

The pipeline's actual output — see [Outputs](outputs.md) for the full table. Every file here is
also mirrored into `../ATLAS-Trade/data/model_inputs/…`.

## `data/data_visualisation/`

Generated PDF plots only (`A_9a_gsct/A_9c_gsct_supply_curves_{region_type}_plots.pdf`,
`A_10_trace/A_10b_trace_supply_curves_plots_{REMIND,ATLAS}.pdf`) — not consumed downstream by
`ATLAS-Trade`, purely for visual QA of the supply curves.

## `data/old_data/`

Legacy pre-Snakemake CSV/XLSX outputs (steel capacity/production/trade by country and
`RemindCode`), kept only for backward comparison against the current pipeline's outputs.
