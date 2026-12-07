# ATLAS-Trade Data Pipeline

This repository is the **data processing pipeline** for the ATLAS-Trade model: a
[Snakemake](https://snakemake.readthedocs.io/)-orchestrated workflow that turns raw bilateral
trade, transport-cost, steel-production, and energy/climate-policy datasets into a set of clean,
model-ready Parquet/CSV files describing the global green steel value chain.

It does not run the trade model itself — it prepares the model's **inputs**.

## What the pipeline does

```mermaid
flowchart LR
    A[External raw datasets\ndata/raw_data/] --> B[Snakemake pre-processing stages\nA_1 … A_10, src/pre_processing/]
    B --> C[Intermediate parquet\ndata/processed_data/]
    C --> B
    B --> D[Final model inputs\ndata/model_inputs/]
    D --> E[../ATLAS-Trade\npik-piam/ATLAS-Trade]
```

Raw external data (bilateral trade, transport costs, tariffs, steel production and trade
statistics, REMIND scenario runs, CBAM/ETS policy data, steel cost curves) is filtered,
harmonised to a common ISO3/region scheme, categorised into steel product groups, and aggregated
regionally. The pipeline is organised into numbered stages (`A_1` through `A_10b`), each
implemented as one or more Snakemake rules — see [Snakemake Workflow](workflow.md).

## Where the outputs go

Every rule that produces a final model input writes it to **two places at once**:

- this repo's own `data/model_inputs/`
- a sibling checkout of the downstream model repo, `../ATLAS-Trade/data/model_inputs/`

That downstream repository is **[pik-piam/ATLAS-Trade](https://github.com/pik-piam/ATLAS-Trade/)**,
which consumes these files directly as its model inputs. If you are working on this pipeline,
you should normally have `ATLAS-Trade` checked out as a sibling directory next to this one so the
external copy step succeeds. See [Outputs](outputs.md) for the full list of deliverables.

## Where to go next

| I want to... | Read |
|---|---|
| Set up my environment and run the pipeline | [Installation](installation.md) |
| Know which raw datasets I need to obtain and where they go | [Data Sources](data_sources.md) |
| Understand the Snakemake rules, stages, and DAG | [Snakemake Workflow](workflow.md) |
| Understand how the Python code is organised | [Code Structure](code_structure.md) |
| Understand the `data/` folder layout and naming conventions | [Data Structure](data_structure.md) |
| See what the pipeline ultimately produces | [Outputs](outputs.md) |

## Authors & acknowledgments

Developed by Philip Horster and Xiurong Hu. Thanks to Philipp Verpoort and Falko Ueckerdt for
methodological advice, data processing, and code structure guidance throughout.
