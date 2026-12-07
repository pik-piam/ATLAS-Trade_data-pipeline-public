# Installation

The project targets **Python 3.11 or 3.12** (`requires-python = ">=3.11,<3.13"`). Environment and
dependency management is handled entirely by [pixi](https://pixi.sh/), configured through
`[tool.pixi.*]` tables in `pyproject.toml` — there is no separate `pixi.toml`. This mirrors the
setup used by the downstream [pik-piam/ATLAS-Trade](https://github.com/pik-piam/ATLAS-Trade/)
model repo.

```powershell
# Install pixi if you don't have it: https://pixi.sh/latest/#installation

# From the repo root, create the environment (reads pyproject.toml / pixi.lock)
pixi install

# Drop into a shell with the environment activated
pixi shell
```

!!! note "Windows only"
    `[tool.pixi.workspace]` currently declares `platforms = ["win-64"]` only. Running on
    macOS/Linux would require adding the relevant platform there and regenerating `pixi.lock`
    (untested — some dependencies such as `bwa`/`gamspy` may need verification on other platforms).

pixi resolves dependencies from two places in `pyproject.toml`:

- `[project.dependencies]` — the core runtime dependencies (installed via PyPI/pip inside the
  pixi environment), plus the package itself (self-installed editable via
  `[tool.pixi.pypi-dependencies]`, equivalent to `pip install -e .`).
- `[dependency-groups]` — optional extras (`docs`, `dev`), each mapped to its own pixi
  **environment** in `[tool.pixi.environments]`.

Every Snakemake rule shells out through `pixi run python scripts/run_XXX.py ...` internally, so
pixi needs to be installed and working regardless of what else you use for interactive work.

## Environments

| Environment | Command | Contains |
|---|---|---|
| `default` | `pixi run <task>` | Core pipeline dependencies |
| `dev` | `pixi run -e dev <task>` | Core deps + `pytest`, `black`, `flake8` |
| `docs` | `pixi run -e docs <task>` | Core deps + `mkdocs`, `mkdocs-material`, `mkdocstrings` |

## Pixi tasks

Defined in `[tool.pixi.tasks]` (and `[tool.pixi.feature.docs.tasks]` for docs-only tasks):

| Task | Command | Purpose |
|---|---|---|
| `dry-run` | `python -m snakemake --dry-run` | Show what would execute without running anything |
| `run` | `python -m snakemake --cores all` | Run the full pipeline |
| `run-a1` … `run-a4` | e.g. `python -m snakemake a_1_region_mapping --cores 1` | Run an individual early-stage rule (no shortcuts defined for A_5–A_10 — invoke those rule names directly, see [Snakemake Workflow](workflow.md)) |
| `dag` / `rulegraph` | `python -m snakemake --dag \| dot -Tpng > ...` | Render DAG / rule graph (requires [Graphviz](https://graphviz.org/) `dot` on `PATH`) |
| `clean` / `clean-logs` | `python -m snakemake clean` / `clean_logs` | Wipe outputs/logs and start fresh |
| `docs-serve` / `docs-build` (docs env only) | `python -m mkdocs serve` / `build` | Serve/build this documentation site locally |

!!! note "Why `python -m snakemake` instead of `snakemake`?"
    All tasks invoke Snakemake (and MkDocs) as a Python module rather than through the
    pip-generated console-script `.exe`. On some Windows machines, AV/EDR software blocks a
    freshly-installed exe launcher with an `Access is denied (os error 5)` error the first time
    it runs; `python -m <module>` sidesteps that entirely.

```powershell
pixi run dry-run
pixi run -e docs docs-serve
```

## Verifying the install

```powershell
pixi run dry-run
```

This performs a Snakemake dry run of the entire workflow and lists every rule/output it would
produce, without touching any files — a good smoke test that the environment and `config.yaml`
are set up correctly.

## License

The pipeline's own code is MIT-licensed — see [`LICENSE`](https://github.com/philouhawi/ATLAS-Trade_data-pipeline/blob/main/LICENSE).
This covers the code in this repository only; it does not extend any rights to the third-party
raw datasets it processes (several of which are proprietary or internal — see
[Data Sources](data_sources.md)), nor to the committed `data/model_inputs/` outputs derived from
them.
