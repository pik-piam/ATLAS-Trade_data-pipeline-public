# Code Structure

```
.
├── Snakefile                  # Main workflow definition (all rules, see workflow.md)
├── config.yaml                 # Single source of truth for all tunable parameters
├── config/
│   └── definitions.py          # Predates config.yaml; still actively imported by several
│                                # src/pre_processing/ stages (see below), not just a
│                                # historical fallback
├── scripts/                    # One thin CLI wrapper script per Snakemake rule
│   ├── run_a1_region_mapping.py
│   ├── run_a2_baci_filtering_by_year_hs.py
│   └── ...                     # ~31 scripts total, invoked by the Snakefile's `shell:` blocks
├── src/
│   ├── utils.py                 # Shared utilities (see below)
│   └── pre_processing/          # All pipeline business logic lives here
│       ├── A_1_processing_regions.py
│       ├── A_1b_processing_regions_ATLAS.py
│       ├── A_2_BACI_filtering.py
│       ├── A_2b_BACI_tariffs_filtering_mapping.py
│       ├── A_2c_BACI_trade_with_tariffs.py
│       ├── A_3a_UNCTAD_filtering.py / A_3a_OECD_filtering_bulk.py
│       ├── A_3b_UNCTAD_filtering_steel.py / A_3b_OECD_filtering_steel.py
│       ├── A_3c_UNCTAD_aggregation.py / A_3c_OECD_aggregation.py
│       ├── A_3d__BACI_transport_merge_processing.py
│       ├── A_3e_categorisation.py
│       ├── A_3f_regional_aggregation.py
│       ├── A_4_WorldSteel_Steel_Production_data_processing.py
│       ├── A_5a_REMIND_shares_processing.py / A_5b_REMIND_regional_aggregation.py / A_5b_ATLAS_regional_aggregation.py
│       ├── A_6_MFA_fabrication_processing.py / A_6b_MFA_fabrication_regional_aggregation.py
│       ├── A_7_CBAM_processing.py
│       ├── A_8_EU_ETS_processing.py
│       ├── A_9a_create_gsct_csv.py / A_9b_gsct_supply_curves.py / A_9c_gsct_supply_curves_plots.py
│       ├── A_10a_trace_supply_curves_{REMIND,ATLAS}.py
│       ├── A_10b_trace_supply_curves_plots_{REMIND,ATLAS}.py
│       └── old_code/            # gitignored — deprecated scripts kept locally, not tracked
└── helper/                      # Ad hoc/exploratory analysis & plotting scripts, gitignored,
                                  # not part of the Snakemake DAG
```

## Naming convention

Every processing module and its wrapper script are prefixed `A_<stage>` matching the Snakefile
stage numbering used throughout [Snakemake Workflow](workflow.md) (`A_1` … `A_10b`). Each stage
typically has:

1. A **processing module** in `src/pre_processing/` containing the actual pandas/numpy logic.
2. A thin **wrapper script** in `scripts/run_a<stage>_*.py` that parses CLI arguments (passed by
   the Snakefile's `shell:` directive) and calls into the processing module.

## Shared modules

### `src/utils.py`

The central utility module, imported across most of `src/pre_processing/`:

- **Config loading** — `load_config()` / `get_config()` read `config.yaml`, resolve all `paths.*`
  entries to absolute paths relative to the repo root, and expand `worldsteel_composites`
  references into flat HS-code lists.
- **Region mapping** — `load_and_clean_region_map()`, `create_region_alias_map()`,
  `create_unm49_to_region_dict()`, `map_regions_to_trade()`, `iso3_to_region()`: load the
  region-mapping CSV/JSON produced by stage A_1/A_1b and merge exporter/importer region codes
  (including the `ATLAS_CODE` "additional region column") onto trade dataframes.
- **General utilities** — `clean_string()`, `filter_year_columns()`, `melt_to_long_format()`,
  `read_excel_with_header()`, `read_mapping_csv()` (multi-encoding CSV reader).
- **Domain-specific processing** — `categorize_steel_products_ws()` (HS6/HS2 → WorldSteel
  product-category mapping, used by A_3e), `map_unctad_chunk()` (used by A_3a),
  `add_constant_usd_column()` / `add_current_usd_column_from_constant()` (USD deflation via the
  [`cet-units`](https://github.com/PhilippVerpoort/cet-units) package, used by A_4).

### `config/definitions.py`

Predates `config.yaml` and is nominally superseded by it, but is **not just a historical
fallback**: the `A_1`/`A_1b` region-mapping scripts, the UNCTAD side of the transport-cost track
(`A_3a_UNCTAD_filtering.py`, `A_3c_UNCTAD_aggregation.py`), `A_3f_regional_aggregation.py`, and
`scripts/run_a3g_region_category_trade_totals.py` still import `defs` from `config.definitions`
and read real values from it (`BASE_DIR`, `OUTPUT_FOLDER`, `UNCTAD_YEARS`, `USD_CONSTANT_YEAR`,
`TRANSPORT_YEAR_MAPPING`, etc.), not merely as a fallback. Any *new* configuration should go into
`config.yaml`, but be aware a few values currently exist in both places and could drift out of
sync — check `config/definitions.py` before assuming `config.yaml` alone is authoritative for a
given stage.

### `helper/`

Exploratory/report-generation scripts (bilateral trade analysis, plotting, `.Rmd` notebooks) that
are not wired into the Snakemake DAG. Gitignored — treat as scratch space, not pipeline code.

## Boilerplate pattern

Most `src/pre_processing/*.py` scripts share a common path-setup block at the top:

```python
current_path = Path(__file__).resolve()
repo_root = current_path.parent.parent
if str(repo_root) not in sys.path:
    sys.path.append(str(repo_root))

from src import utils
from config import definitions as defs   # actively used in several stages, not just a fallback
```

followed by loading `config.yaml` (directly via `yaml.safe_load` or through `utils.load_config()`)
and then the stage-specific processing logic.
