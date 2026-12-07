!!! warning "Superseded"
    This quick reference predates the OECD transport-cost track and stages A_9 (GSCT) / A_10
    (TRACE), and is kept only for historical reference. See [Snakemake Workflow](../workflow.md)
    for the current, complete documentation.

# Snakemake Quick Reference

## Most Common Commands

```bash
# Dry run (show what would execute)
snakemake --dry-run

# Run everything with 4 cores
snakemake --cores 4

# Run one rule
snakemake a_2_baci_filtering --cores 1
snakemake a_5b_remind_regional_aggregation --cores 4
snakemake a_6_mfa_fabrication --cores 1
snakemake a_7_cbam_processing --cores 1

# See what outputs a rule generates
snakemake a_3e_categorisation --cores 1 --touch

# View logs
tail -f logs/a_2_baci_filtering.log
```

## Execution Flows for Testing

### Flow 1: Region Mapping Only (Fastest, ~1 min)
```bash
snakemake a_1_region_mapping --cores 1
# Check: data/processed_data/Remind_H12_unm49_iso3_region_mapping.{csv,json} exist
```

### Flow 2: Minimal Linear Path (~15-30 min depending on data size)
```bash
snakemake a_1_region_mapping --cores 1
snakemake a_2_baci_filtering --cores 1
snakemake a_3a_unctad_filtering --cores 1
snakemake a_3b_unctad_steel_filtering --cores 1
snakemake a_3c_unctad_aggregation --cores 1
snakemake a_3d_baci_unctad_merge --cores 1
snakemake a_3e_categorisation --cores 1
snakemake a_3f_regional_aggregation --cores 1
snakemake a_4_worldsteel_production --cores 1
snakemake a_5a_remind_shares --cores 4  # Parallel by scenario
snakemake a_5b_remind_regional_aggregation --cores 4
snakemake a_6_mfa_fabrication --cores 1
snakemake a_7_cbam_processing --cores 1
```

### Flow 3: Full Parallel (~20-40 min)
```bash
snakemake --cores all
# Snakemake automatically determines which rules can run in parallel
```

## File Locations

| Stage | Output File(s) | Location |
|-------|------------------|----------|
| A_1 | Region mappings | `data/processed_data/Remind_H12*.{csv,json}` |
| A_2 | BACI steel trade | `data/processed_data/A_2a_BACI_steel_trade_iso3.parquet` |
| A_3a | Transport costs | `data/raw_data/filtered_transport_costs_*.csv` |
| A_3b | Steel transport | `data/processed_data/A_3b_UNCTAD_steel_...parquet` |
| A_3c | Regional transport | `data/processed_data/A_3c_UNCTAD_regional...parquet` |
| A_3d | Merged trade+transport | `data/processed_data/A_3d_merged...parquet` |
| A_3e | Categorized trade | `data/processed_data/A_3e_categorised...parquet` |
| A_3f | Regional trade (MODEL INPUT) | `data/model_inputs/A_3f_categorised...parquet` |
| A_4 | Steel production | `data/processed_data/A_4_steel_production...parquet` |
| A_5a | REMIND scenario steel shares | `data/processed_data/A_5a_REMIND_steel_data/A_5a_steel_data_{scenario}.parquet` |
| A_5b | REMIND regional aggregated | `data/model_inputs/A_5b_REMIND_regional_dri_share_and_steel_demand.parquet` |
| A_6 | MFA fabrication | `data/model_inputs/A_6_MFA_fabrication_data.parquet` |
| A_7 | CBAM CO2 intensities + REMIND shares | `data/model_inputs/A_7_CBAM_merged.parquet` |

## Understanding Dependencies

```
A_1 (Region Mapping)
├─→ A_2 (BACI Filtering)
│   └─→ A_3d (Merge)
│       └─→ A_3e (Categorization)
│           └─→ A_3f (Regional Aggregation)
├─→ A_3a (UNCTAD Raw Filtering)
│   └─→ A_3b (UNCTAD Steel Filtering)
│       └─→ A_3c (UNCTAD Aggregation)
│           └─→ A_3d (Merge)
├─→ A_4 (WorldSteel Production)
├─→ A_5a (REMIND Shares) [4 scenarios in parallel]
│   └─→ A_5b (REMIND Regional Aggregation)
│       └─→ A_7 (CBAM + REMIND Merge)
└─→ A_6 (MFA Fabrication)
```

**Key point**: A_3a can run in parallel with A_2 (no dependencies between them).
**Key point**: A_5a processes all 4 scenarios in parallel (no dependencies between scenarios).
**Key point**: A_5b depends on all A_5a outputs being complete.
**Key point**: A_6 (MFA Fabrication) has no dependencies and can run standalone.
**Key point**: A_7 (CBAM + REMIND) depends on A_5b and can run once A_5b is complete.

## Output Format

Outputs are **Parquet files** (compressed, fast) except:
- A_1 produces CSV + JSON for region mapping
- A_3a produces CSV for raw transport costs
- A_5, A_6, and A_7 produce Parquet files for all outputs

## Modify Config

Edit `config.yaml` to change:
```yaml
years:
  start: 1995
  end: 2024
  base: 2015

transport_years:
  - 2016
  - 2017
  # ...
```

No Snakefile changes needed—just restart.

## Debugging Commands

```bash
# Show all outputs
snakemake --dry-run --verbose

# Show rule details
snakemake a_2_baci_filtering --dry-run --verbose

# List all rules
snakemake --list

# Check what inputs a rule needs
snakemake a_3d_baci_unctad_merge --dry-run

# Visualize dependency graph (requires graphviz)
snakemake --dag | dot -Tpng > dag.png
snakemake --rulegraph | dot -Tpng > rules.png
```

## If Something Fails

```bash
# 1. Check the log
cat logs/rule_name.log

# 2. Run with verbose output
snakemake rule_name --cores 1 --verbose

# 3. Unlock if stuck
snakemake --unlock

# 4. Clean and restart
snakemake clean
snakemake --cores all
```

## Migration from DVC

**You can keep DVC running** during transition:

```bash
# Old way (DVC)
dvc repro

# New way (Snakemake)
snakemake --cores all

# Run both
dvc pipeline show
snakemake --dag
```

Both will coexist; no conflicts.

---

For full documentation, see [Snakemake Workflow](../workflow.md) (or the archived
[legacy guide](snakemake_guide.md)).
