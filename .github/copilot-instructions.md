# Copilot Instructions for ATLAS-Trade Data Pipeline

## Development Environment

This project uses:
1. **PowerShell** (not bash/sh) - All terminal commands must be PowerShell-compatible
2. **pixi** - Python environment manager for dependency management
3. **Snakemake** - Workflow orchestration
4. **Windows OS** - All commands should work on Windows PowerShell

## Command Guidelines

### ❌ AVOID (Unix/Linux commands)
- `head`, `tail` - Use PowerShell equivalents instead
- `grep` - Use `Select-String` instead
- `cut`, `awk` - Use PowerShell Select-Object instead
- `|` piping to Unix tools

### ✅ USE (PowerShell equivalents)

| Unix Command | PowerShell Equivalent |
|---|---|
| `head -n 50 file.txt` | `Get-Content file.txt \| Select-Object -First 50` |
| `tail -n 50 file.txt` | `Get-Content file.txt \| Select-Object -Last 50` |
| `grep pattern file.txt` | `Select-String -Path file.txt -Pattern "pattern"` |
| `ls -la` | `Get-ChildItem -Force` or `ls` |
| `cat file.txt` | `Get-Content file.txt` |
| `mkdir dir` | `New-Item -ItemType Directory -Name dir` or `md dir` |
| `rm file` | `Remove-Item file -Force` |
| `mv old new` | `Move-Item old new` |

### Running Python Scripts

**WITH pixi environment:**
```powershell
# Correct
pixi run python scripts/my_script.py arg1 arg2

# Or use the environment directly
.\.pixi\envs\default\python.exe scripts/my_script.py arg1 arg2
```

**DON'T use bare `python`** unless the pixi environment is already activated.

### Running Terminal Commands

**Single command:**
```powershell
cd "path/to/repo" && pixi run snakemake -n
```

**Multiple commands (use semicolon, NOT &&):**
```powershell
cd path; pixi run python script.py; Get-ChildItem
```

### File Operations

**Reading file content:**
```powershell
# First 50 lines
Get-Content filePath | Select-Object -First 50

# Last 50 lines  
Get-Content filePath | Select-Object -Last 50

# Specific range (lines 10-20)
Get-Content filePath | Select-Object -Index (9..19)

# All content
Get-Content filePath

# Line count
(Get-Content filePath | Measure-Object -Line).Lines
```

**Searching files:**
```powershell
# Find text in file
Select-String -Path "*.py" -Pattern "pattern"

# Recursive search in directory
Get-ChildItem -Recurse -Include "*.py" | Select-String "pattern"

# Count occurrences
(Select-String -Path file.txt -Pattern "pattern").Count
```

### Output Redirection

**Save command output to file:**
```powershell
command | Out-File output.txt
# or
command > output.txt
```

**Append to file:**
```powershell
command >> output.txt
```

**Capture output (don't display):**
```powershell
$output = command
```

## Project-Specific Notes

### Working Directory
- All commands run from the repository root
- Use relative paths from this directory

### Environment Setup
- **Never** suggest running `pip install` directly
- **Always** use `pixi add package` or `pixi install` for dependency management
- Check pixi.toml for available packages before suggesting installs

### Data Paths
- Raw data: `data/raw_data/`
- Processed data: `data/processed_data/`
- Model inputs: `data/model_inputs/`
- Configuration: `config.yaml`, `config/definitions.py`

### Configuration Management
- Intended production configuration: `config.yaml` (YAML-based)
- `config/definitions.py` (Python) predates config.yaml but is still actively imported by
  several `src/pre_processing/` stages — not merely a fallback. A few values
  (e.g. `USD_CONSTANT_YEAR`) exist in both places and can drift; check both before assuming
  config.yaml alone is authoritative for a given stage
- Always prefer config.yaml for *new* configuration

## Common Issues & Fixes

### Module Not Found
**Problem:** `ModuleNotFoundError: No module named 'X'`
**Solution:** Use pixi environment
```powershell
pixi run python script.py
```

### Parquet Errors
**Problem:** `fastparquet` or `pyarrow` not found
**Solution:** Ensure running via pixi
```powershell
pixi run python -c "import pyarrow; print(pyarrow.__version__)"
```

### Snakemake DAG Errors
**Problem:** `MissingRuleException`
**Solution:** Verify Snakefile syntax and input files exist
```powershell
pixi run snakemake -n  # Dry run first
```

### Running Snakemake with Wildcards
**Problem:** Cannot run a specific rule directly if it contains wildcards
**Solution:** Provide the full target file path with wildcards resolved, or run the entire workflow
```powershell
# ❌ WRONG - rule name with wildcards doesn't work
pixi run snakemake categorise_steel_products

# ✅ CORRECT - provide full expanded target path
pixi run snakemake data/processed_data/A_3e_categorised_trade/A_3e_categorised_bilateral_trade_and_transport_costs_iso3_HS72_Y2007.parquet

# ✅ CORRECT - run files of a chapter individually
# Force rerun A_2a for HS26, years 1996-2024        
>> for ($year = 1996; $year -le 2024; $year++) {
>>     snakemake "data/processed_data/A_2a_BACI_steel_trade/A_2a_BACI_steel_trade_iso3_HS26_Y$year.parquet" --forcerun --cores 4

# ✅ CORRECT - run entire workflow
pixi run snakemake --cores 1
```

**Important:** Snakemake rules with wildcards (e.g., `rule categorise_steel_products:`) cannot be targeted directly by name. Always specify the complete file path with all wildcards instantiated.

## When Suggesting Code

1. **Terminal commands** → Always PowerShell-compatible
2. **Python scripts** → Should work with pixi environment
3. **File paths** → Use Windows backslashes or forward slashes (both work in PowerShell)
4. **Comments** → Clearly indicate which environment (pixi/local) is needed

## Examples

### ✅ Correct Approach
```powershell
# Check first 10 lines of a file
Get-Content src/utils.py | Select-Object -First 10

# Run Python script through pixi
pixi run python scripts/my_script.py --arg value

# View directory structure
Get-ChildItem -Recurse data/
```

### ❌ Incorrect Approach
```
# DON'T USE UNIX COMMANDS
head -10 src/utils.py
python scripts/my_script.py
ls -la data/
```

---

**Last Updated:** 2026-04-09
**Environment:** Windows 11, PowerShell 5.1+, pixi
