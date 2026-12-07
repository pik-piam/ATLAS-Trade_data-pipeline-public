# ATLAS-Trade Data Pipeline

A [Snakemake](https://snakemake.readthedocs.io/)-orchestrated data processing pipeline that turns
raw bilateral trade, transport-cost, steel-production, and energy/climate-policy datasets into
clean, model-ready inputs for the **ATLAS-Trade** global green steel trade model.

This repo prepares data — it does not run the trade model itself. Its outputs feed
**[pik-piam/ATLAS-Trade-public](https://github.com/pik-piam/ATLAS-Trade-public/)**, consumed directly from
`data/model_inputs/`.

## Quick start

```powershell
# Install pixi: https://pixi.sh/latest/#installation
pixi install

# Obtain the raw datasets under data/raw_data/ (see docs/data_sources.md)

# Dry run to check everything is wired up
pixi run dry-run

# Run the full pipeline
pixi run run
```

## Full documentation

The complete documentation site (installation, data source requirements, the Snakemake workflow
and rule reference, code structure, data structure, and outputs) lives under [`docs/`](docs/) and
is built with [MkDocs](https://www.mkdocs.org/) + [Material](https://squidfunk.github.io/mkdocs-material/):

```powershell
pixi run -e docs docs-serve
```

then open http://127.0.0.1:8000 in a browser. Start at [`docs/index.md`](docs/index.md).

## Repository layout

- `Snakefile`, `config.yaml` — workflow definition and configuration
- `src/pre_processing/` — processing logic, one module per pipeline stage
- `scripts/` — thin CLI wrappers invoked by Snakemake rules
- `data/` — raw inputs, intermediate outputs, and final model inputs (not included in this
  repo: obtain the raw inputs and run the pipeline; see [`docs/data_structure.md`](docs/data_structure.md))

## Authors & acknowledgments

Developed by Philip Horster and Xiurong Hu. Thanks to Philipp Verpoort and Falko Ueckerdt for
methodological advice, data processing, and code structure guidance throughout.
