# Installation

The project targets **Python 3.11** and is managed entirely by [pixi](https://pixi.sh/), configured
through the `[tool.pixi.*]` tables in `pyproject.toml` (there is no separate `pixi.toml`).

```powershell
# Install pixi: https://pixi.sh/latest/#installation

# From the repo root, create the environment (reads pyproject.toml / pixi.lock)
pixi install
```

`[tool.pixi.workspace]` declares `win-64` and `linux-64`.

Every Snakemake rule runs its step as `pixi run python scripts/run_XXX.py ...`, so pixi must be
installed and on `PATH`.

## Environments

| Environment | Command | Contains |
|---|---|---|
| `default` | `pixi run <task>` | Pipeline dependencies |
| `dev` | `pixi run -e dev <task>` | + `pytest`, `black`, `flake8` |
| `docs` | `pixi run -e docs <task>` | + `mkdocs`, `mkdocs-material`, `mkdocstrings` |

## Pixi tasks

| Task | Command | Purpose |
|---|---|---|
| `dry-run` | `python -m snakemake --dry-run` | Show what would run, without running anything |
| `run` | `python -m snakemake --cores all --resources network_io=2` | Build every model input |
| `dag` / `rulegraph` | `python -m snakemake --dag \| dot -Tpng > ...` | Render the job / rule graph (needs [Graphviz](https://graphviz.org/) `dot` on `PATH`) |
| `docs-serve` / `docs-build` (docs env) | `python -m mkdocs serve` / `build` | Serve / build this documentation |

!!! note "Why `python -m snakemake` instead of `snakemake`?"
    All tasks call Snakemake (and MkDocs) as a Python module rather than through the
    pip-generated console-script `.exe`. On some Windows machines, security software blocks such
    launchers with `Access is denied (os error 5)`; `python -m <module>` avoids that.

## Checking the setup

```powershell
pixi run dry-run
pixi run -e dev python -m pytest tests
```

The dry run lists every job the workflow would run without touching any file; it fails early if a
raw input is missing (see [Data Sources](data_sources.md)).

## License

The pipeline's code is MIT-licensed (see `LICENSE`). This covers the code in this repository only;
it grants no rights to the third-party raw datasets it processes (several are proprietary or
internal, see [Data Sources](data_sources.md)) or to outputs derived from them.
