# ATLAS-Trade Data Pipeline

A [Snakemake](https://snakemake.readthedocs.io/) pipeline that turns raw bilateral trade,
transport-cost, production, material-flow (REMIND-MFA), REMIND scenario, CO2-policy and supply-curve
data into the model inputs of **[pik-piam/ATLAS-Trade-public](https://github.com/pik-piam/ATLAS-Trade-public/)**,
for steel and primary plastics.

This repo prepares data; it does not run the trade model. Every model input is written to
`data/model_inputs/` and copied to `../ATLAS-Trade-public/data/model_inputs/` (set
`ATLAS_TRADE_REPO` to point elsewhere).

## Before you start

- **[Pixi](https://pixi.sh)** is the only supported package manager.
- **Raw data is not included.** Several sources are proprietary or unpublished; see
  [`docs/data_sources.md`](docs/data_sources.md) for what is needed and where it goes. Point
  `ATLAS_RAW_DATA` at the raw-data folder if it is not in `data/raw_data/`.

## Quick start

```powershell
pixi install

# Check that everything is wired up (runs nothing)
pixi run dry-run

# Build all model inputs
pixi run run
```

## Documentation

The documentation (installation, data sources, workflow and rule reference, code and data
structure, outputs) is in [`docs/`](docs/) and can be served locally:

```powershell
pixi run -e docs docs-serve
```

then open http://127.0.0.1:8000.

## Repository layout

- `Snakefile`, `config.yaml`: workflow definition and parameters
- `config/paths.py`: all data locations
- `src/pre_processing/`: processing logic, one module per stage
- `scripts/`: thin CLI runners called by the Snakemake rules
- `tests/`: pytest suite (`pixi run -e dev python -m pytest tests`)

## Authors & acknowledgments

Developed by Philip Horster and Xiurong Hu. Thanks to Philipp Verpoort and Falko Ueckerdt for
methodological advice, data processing, and code structure guidance throughout.
