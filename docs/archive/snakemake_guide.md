!!! warning "Superseded"
    This guide predates the OECD transport-cost track and stages A_9 (GSCT) / A_10 (TRACE), and
    is kept only for historical reference. See [Snakemake Workflow](../workflow.md) for the
    current, complete documentation.

# ATLAS Trade Data Pipeline - Snakemake Workflow

## Overview

This document describes the Snakemake workflow conversion of the ATLAS-Trade data processing pipeline. The Snakefile orchestrates the same 10 stages as the original DVC pipeline, with improved dependency tracking and parallelization.

## File Structure

```
.
├── Snakefile              # Main workflow definition
├── config.yaml            # Configuration parameters
├── SNAKEMAKE_GUIDE.md     # This file
├── scripts/               # Wrapper scripts (unchanged from DVC)
│   ├── run_a1_*.py
│   ├── run_a2_*.py
│   └── ...
├── src/pre_processing/    # Processing modules (unchanged)
│   ├── A_1_processing_regions.py
│   ├── A_2_BACI_filtering.py
│   └── ...
└── data/
    ├── raw_data/          # Input data
    ├── processed_data/    # Intermediate outputs
    └── model_inputs/      # Final outputs
```

## Key Differences from DVC

| Aspect | DVC | Snakemake |
|--------|-----|-----------|
| **Configuration** | `dvc.yaml` | `Snakefile` + `config.yaml` |
| **Rule language** | YAML | Python + Shell |
| **Parallelization** | Built-in via `--jobs` | Built-in via `--cores` |
| **Dependency tracking** | Implicit via file hashing | Explicit via input/output declarations |
| **Reproducibility** | Timestamp + hash based | Timestamp based (faster rebuilds) |
| **Dry runs** | `dvc dag` | `snakemake --dry-run` |

## Workflow Stages

### Stage A_1: Region Mapping
- **Input**: Region mapping definitions
- **Output**: ISO3/Remind/H12 region mappings (CSV + JSON)
- **Rule**: `a_1_region_mapping`
- **Dependencies**: None (can run standalone)

### Stage A_2: BACI Steel Filtering
- **Input**: Raw BACI trade data (HS92 V202601 directory)
- **Output**: Filtered steel trade by ISO3 countries
- **Rule**: `a_2_baci_filtering`
- **Dependencies**: A_1 (indirectly via region mapping)

### Stage A_3a: UNCTAD Raw Filtering
- **Input**: None (downloads from UNCTAD)
- **Output**: Transport costs CSV for years 2016-2021
- **Rule**: `a_3a_unctad_filtering`
- **Dependencies**: None (can run in parallel with A_2)

### Stage A_3b: UNCTAD Steel Filtering
- **Input**: Filtered transport costs (A_3a outputs)
- **Output**: Steel-specific transport costs
- **Rule**: `a_3b_unctad_steel_filtering`
- **Dependencies**: A_3a

### Stage A_3c: UNCTAD Aggregation
- **Input**: Country-level steel transport costs (A_3b)
- **Output**: Region-level aggregated transport costs
- **Rule**: `a_3c_unctad_aggregation`
- **Dependencies**: A_3b

### Stage A_3d: BACI-UNCTAD Merge
- **Input**: A_2 (BACI) + A_3c (transport)
- **Output**: Bilateral trade with transport costs
- **Rule**: `a_3d_baci_unctad_merge`
- **Dependencies**: A_2, A_3c

### Stage A_3e: Categorization
- **Input**: Merged data + region mapping
- **Output**: Categorized products (flat, long, pipe, etc.)
- **Rule**: `a_3e_categorisation`
- **Dependencies**: A_3d, A_1

### Stage A_3f: Regional Aggregation
- **Input**: Categorized bilateral data
- **Output**: Regional aggregated trade for model
- **Rule**: `a_3f_regional_aggregation`
- **Dependencies**: A_3e

### Stage A_4: WorldSteel Production
- **Input**: Raw WorldSteel production data directory
- **Output**: Categorized production by ISO3 and region
- **Rule**: `a_4_worldsteel_production`
- **Dependencies**: A_1 (region mapping)

### Stage A_5: REMIND Steel Shares (Two-step workflow)

#### Stage A_5a: REMIND Steel Shares Processing
- **Input**: REMIND MIF scenario files (NPi2025, PkBudg650, PkBudg750, PkBudg1000)
- **Output**: Steel production data with shares (DRI, SCRAP, BF-BOF) by scenario as Parquet files
- **Rule**: `a_5a_remind_shares`
- **Dependencies**: None (can run standalone, parallel by scenario)
- **Output location**: `data/processed_data/A_5a_REMIND_steel_data/`

#### Stage A_5b: REMIND Regional Aggregation
- **Input**: All scenario parquet files from A_5a
- **Output**: Consolidated regional table with all scenarios combined
- **Rule**: `a_5b_remind_regional_aggregation`
- **Dependencies**: A_5a (all scenarios)
- **Output location**: `data/model_inputs/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet` (and external copy to ATLAS-Trade)

### Stage A_6: MFA Fabrication Data
- **Input**: MFA fabrication market CSV file
- **Output**: Fabrication data converted from t to Mt as Parquet
- **Rule**: `a_6_mfa_fabrication`
- **Dependencies**: None (can run standalone)
- **Output location**: `data/model_inputs/A_6_MFA_fabrication_data.parquet`

### Stage A_7: CBAM CO2 Intensity and REMIND Shares Merge
- **Input**: 
  - CBAM CO2 intensity CSV file (time-invariant, per region)
  - REMIND share data parquet from A_5b (time-variant, per region/year/scenario)
- **Output**: Merged parquet file with tidy format containing REGION, Year, Scenario, CO2 intensity columns, share columns, derived columns (SCRAP_BOF_Share, SCRAP_new_Share, BF_BOF_new_Share), and Weighted_CO2_intensity
- **Rule**: `a_7_cbam_processing`
- **Dependencies**: A_5b (REMIND regional shares)
- **Output location**: `data/model_inputs/A_7_CBAM_merged.parquet` + `../ATLAS-Trade/data/model_inputs/A_7_CBAM_merged.parquet`
- **Configuration**: CBAM settings in `config.yaml` (co2_intensities_file, technologies, region_column)

### Stage A_8: EU ETS Price Projections and CBAM Factor
- **Input**: 
  - EU-ETS-price_projections.xlsx (from data/cbam_data/)
  - free-allocations-cbam-factor.xlsx (from data/cbam_data/)
  - Region mapping CSV (from A_1)
- **Output**: Parquet file with structure: Region, year, Bound, CO2_price, cbam_factor
- **Rule**: `a_8_ets_price_projections`
- **Dependencies**: A_1 (region mapping)
- **Output location**: `data/model_inputs/A_8_EU_ETS_price_projections.parquet` + `../ATLAS-Trade/data/model_inputs/A_8_EU_ETS_price_projections.parquet`
- **Configuration**: ETS settings in `config.yaml` (price_projections_file, cbam_factor_file, years range)
- **Processing**:
  - Filters to year range 2023-2050 (from config.yaml)
  - Maps regions to REMIND region codes
  - Averages multiple CO2-price values for same region/year/bound triplet
  - CBAM factor is the same for all bounds (repeated for each bound)
  - Ensures all REMIND regions are included (with empty cells if no data)
  - Regions not in REMIND mapping are excluded

## Installation & Setup

### Prerequisites

```bash
# In your venv, ensure snakemake is installed
pip install snakemake>=7.0
```

The `snakemake>=9.18.2` dependency is already in your `pyproject.toml`.

### First Run

```bash
# Activate your environment
source .venv/bin/activate  # or on Windows: .venv\Scripts\Activate.ps1

# Validate the workflow (dry run)
snakemake --dry-run

# Show the execution plan
snakemake --dry-run --verbose

# View the DAG
snakemake --dag | dot -Tpng > workflow_dag.png
```

## Running the Workflow

### Execute All Stages
```bash
# Run with 4 parallel jobs
snakemake --cores 4

# Run with all available cores
snakemake --cores all
```

### Run Specific Rules
```bash
# Run only region mapping
snakemake a_1_region_mapping --cores 1

# Run everything up to BACI filtering (inclusive)
snakemake a_2_baci_filtering --cores all

# Run specific target output
snakemake data/processed_data/A_3e_categorised_bilateral_trade_and_transport_costs_iso3.parquet --cores 1
```

### Run in Stages (Recommended for Testing)
```bash
# Stage 1: Region mapping
snakemake a_1_region_mapping --cores 1

# Stage 2: BACI filtering
snakemake a_2_baci_filtering --cores 1

# Stage 3a-3c: UNCTAD (can run in parallel with 3d inputs)
snakemake a_3a_unctad_filtering --cores 1
snakemake a_3b_unctad_steel_filtering --cores 1
snakemake a_3c_unctad_aggregation --cores 1

# Continue with remaining stages...
```

## Advanced Usage

### Unlock locked files (if interrupted)
```bash
snakemake --unlock
```

### Force re-run (ignore cache)
```bash
snakemake --cores all --force
```

### Generate HTML report
```bash
snakemake --cores all --report report.html
```

### Profile execution
```bash
snakemake --cores all --profile
```

### Debug mode
```bash
snakemake --cores 1 --verbose --keepgoing
```

## Configuration

Edit `config.yaml` to adjust:
- Year ranges (`start`, `end`, `base`)
- Transport data years
- UNCTAD parameters
- Resource allocation
- Logging verbosity
- REMIND scenarios and paths (for A_5)
- MFA fabrication input file (for A_6)
- CBAM CO2 intensity file and technologies (for A_7)
- ETS price projections file and year range (for A_8)

Changes to `config.yaml` **do not require** changes to the `Snakefile`.

## Logs

All rule executions are logged to `logs/`

```
logs/
├── a_1_region_mapping.log
├── a_2_baci_filtering.log
├── a_3a_unctad_filtering.log
├── ...
├── a_4_worldsteel_production.log
├── a_5a_remind_shares_{scenario}.log
├── a_5b_remind_regional_aggregation.log
├── a_6_mfa_fabrication.log
├── a_7_cbam_processing.log
└── a_8_ets_price_projections.log
```

View logs:
```bash
tail -f logs/a_2_baci_filtering.log  # Follow in real-time
cat logs/a_2_baci_filtering.log      # View complete log
```

## Cleanup

Remove outputs and start fresh:

```bash
# Remove all outputs and logs
snakemake clean

# Remove only logs
snakemake clean_logs

# Or manually (preserves raw_data)
rm -rf data/processed_data/*
rm -rf data/model_inputs/*
rm -rf logs/
```

## Troubleshooting

### Issue: "Missing input file for rule..."
- **Cause**: Dependency rule hasn't run or failed
- **Solution**: Run the parent rule first, check logs
```bash
snakemake a_3a_unctad_filtering --cores 1  # Ensure parent runs
```

### Issue: "PermissionError" or "File is locked"
- **Cause**: Snakemake interrupted or locked by another process
- **Solution**: 
```bash
snakemake --unlock
rm -rf .snakemake/
```

### Issue: "Python module not found"
- **Cause**: Environment not activated or packages not installed
- **Solution**:
```bash
source .venv/bin/activate
pip install -r requirements.txt  # or: pip install -e .
```

### Issue: "Rule failed" with no clear error
- **Solution**: Check the log file
```bash
cat logs/rule_name.log
snakemake rule_name --cores 1 --verbose
```

## Performance Optimization

For large datasets, consider:

```bash
# Increase cores for parallel processing
snakemake --cores 8 --jobs 8

# Use resume to avoid re-running completed stages
snakemake --cores all --rerun-incomplete

# Profile memory usage
snakemake --cores all --profile-report profile.html
```

## Next Steps

1. **Test A_1**: `snakemake a_1_region_mapping --cores 1`
2. **Validate output**: Verify `data/processed_data/Remind_H*.{csv,json}` exist
3. **Test A_2-A_4**: Run remaining rules in sequence
4. **Test A_5**: `snakemake a_5b_remind_regional_aggregation --cores 4` (processes all scenarios in parallel)
5. **Test A_6**: `snakemake a_6_mfa_fabrication --cores 1`
6. **Test A_7**: `snakemake a_7_cbam_processing --cores 1` (requires A_5b output)
7. **Test A_8**: `snakemake a_8_ets_price_projections --cores 1` (requires A_1 output)
8. **Full run**: `snakemake --cores all`
9. **Compare outputs**: Verify outputs match DVC results

## Integration with DVC

You can run both DVC and Snakemake in parallel during transition:

```bash
# Keep DVC for reference
dvc dag

# Run Snakemake alongside
snakemake --cores 4 --dry-run

# Once tested, you can deprecate DVC stages
```

## Questions or Issues?

- Check rule docstrings in `Snakefile`
- Enable verbose mode: `snakemake --verbose`
- Review `config.yaml` for adjustable parameters
- Check logs in `logs/` directory
