# Code Structure

```
.
├── Snakefile          # Workflow definition (see Snakemake Workflow)
├── config.yaml        # Tunable parameters
├── config/
│   ├── paths.py       # Every filesystem location (env var > config.yaml > default)
│   └── definitions.py # Older Python configuration, still imported by A_1/A_1b and the UNCTAD track
├── scripts/           # One thin CLI runner per rule (run_a<stage>_*.py)
├── src/
│   ├── utils.py       # Shared utilities
│   └── pre_processing/
│       ├── A_1_*, A_1b_*                     # region mappings
│       ├── A_2_*, A_2b_*, A_2c_*             # BACI trade and tariffs
│       ├── A_3a_* … A_3c_*                   # UNCTAD / OECD transport costs
│       ├── A_3d__*, A_3d1_*, A_3d2_*         # merge, manual review, outlier correction
│       ├── cross_country_price_reference.py  # p_ratio_c used by A_3d2
│       ├── A_3e_*, A_3f_*, A_3h_*            # categorisation, aggregation, export mix index
│       ├── A_4_*                             # WorldSteel production
│       ├── A_5a_* … A_5f_*, A_5_*_utils.py   # REMIND trajectories, GEM/OECD capacity, growth caps
│       ├── A_6_*, A_6b_*, A_6c_*, A_6d_*     # REMIND-MFA steel and plastics
│       ├── A_7_*, A_7b_*, A_8_*              # CO2 intensities, EU ETS prices
│       ├── A_10a_*                           # TRACE supply curves
│       ├── A_11a_*, A_11d_*, A_11e_*, A_11_steel_iq_utils_curve_fitting.py  # Steel-iq curves
│       └── A_12a_*                           # MIC3 cost shifts
└── tests/             # pytest suite (pixi run -e dev python -m pytest tests)
```

## Naming convention

Every processing module and its runner are prefixed `A_<stage>`, matching the stage numbering in
[Snakemake Workflow](workflow.md). Each stage has:

1. a **processing module** in `src/pre_processing/` with the pandas/numpy logic, and
2. a thin **runner** in `scripts/run_a<stage>_*.py` that parses the CLI arguments passed by the
   Snakefile's `shell:` directive and calls the module.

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

### `config/paths.py`

The single source of every filesystem location. Relocatable roots resolve as environment variable >
`config.yaml` `paths:` > in-repo default: `ATLAS_RAW_DATA`, `ATLAS_CBAM_DATA`,
`ATLAS_MFA_INPUT_DIRECTORY` and `ATLAS_TRADE_REPO` (the model repo receiving copies of the model
inputs, default `../ATLAS-Trade-public`).

### `config/definitions.py`

Predates `config.yaml` and is still imported by the A_1/A_1b region scripts, the UNCTAD
transport-cost modules and `A_3f_regional_aggregation.py`. New settings belong in `config.yaml`;
check `definitions.py` before assuming `config.yaml` alone is authoritative for those stages.

## Boilerplate pattern

Most `src/pre_processing/*.py` modules start with the same path setup, so they can be imported by
the runners and the tests:

```python
current_path = Path(__file__).resolve()
repo_root = current_path.parents[2]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from src import utils
```

followed by loading `config.yaml` (via `utils.get_config()` or `yaml.safe_load`) and the
stage-specific logic.
