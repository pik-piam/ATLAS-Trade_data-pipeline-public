# ATLAS-Trade Data Pipeline

This repository is the **data processing pipeline** for the ATLAS-Trade model: a
[Snakemake](https://snakemake.readthedocs.io/) workflow that turns raw bilateral trade,
transport-cost, production, material-flow, REMIND scenario and CO2-policy datasets into the
model-ready Parquet/CSV files ATLAS-Trade reads. It covers steel and primary plastics.

It does not run the trade model itself; it prepares the model's **inputs**.

## What the pipeline does

```mermaid
flowchart LR
    A[Raw datasets\ndata/raw_data/] --> B[Snakemake stages\nA_1 … A_12, src/pre_processing/]
    B --> C[Intermediate files\ndata/processed_data/]
    C --> B
    B --> D[Model inputs\ndata/model_inputs/]
    D --> E[../ATLAS-Trade-public/data/model_inputs/]
```

Raw data is filtered, harmonised to ISO3 countries and two region sets (REMIND's 12 H12 regions
and ATLAS's 27 regions), categorised into product groups and aggregated regionally. The stages are
numbered `A_1` to `A_12`; see [Snakemake Workflow](workflow.md).

## Where the outputs go

Every rule that produces a model input writes it to **two places**:

- this repo's `data/model_inputs/` (a few inputs stay in `data/processed_data/`, see
  [Outputs](outputs.md))
- the model repo's `data/model_inputs/`, by default the sibling checkout
  `../ATLAS-Trade-public/` ([pik-piam/ATLAS-Trade-public](https://github.com/pik-piam/ATLAS-Trade-public/)).
  Set the environment variable `ATLAS_TRADE_REPO` (or `paths.atlas_trade_repo` in `config.yaml`)
  to point elsewhere.

## Where to go next

| I want to... | Read |
|---|---|
| Set up the environment and run the pipeline | [Installation](installation.md) |
| Know which raw datasets I need and where they go | [Data Sources](data_sources.md) |
| Understand the Snakemake rules and stages | [Snakemake Workflow](workflow.md) |
| Understand how the Python code is organised | [Code Structure](code_structure.md) |
| Understand the `data/` folder layout | [Data Structure](data_structure.md) |
| See what the pipeline produces | [Outputs](outputs.md) |

## Authors & acknowledgments

Developed by Philip Horster and Xiurong Hu. Thanks to Philipp Verpoort and Falko Ueckerdt for
methodological advice, data processing, and code structure guidance throughout.
