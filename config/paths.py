"""Single source of truth for every filesystem path in the ATLAS-Trade pipeline.

All roots and named dataset locations are defined here and imported by the
Snakefile (`from config import paths as P`), by `config/definitions.py`
(back-compat shims), by `src/utils.py`, and by the TRACE modules.

Precedence for each *relocatable* root: environment variable > `config.yaml`
`paths:` value > in-repo default.

Relocatable roots (`RAW_DATA`, `CBAM_DATA`, `ATLAS_TRADE`) are exposed as absolute
`Path`s when overridden, so the (large) source datasets can live outside the repo
(e.g. on a network drive). In-repo roots (`PROCESSED_DATA`, `MODEL_INPUTS`,
`VISUALISATION`, `LOGS`) stay repo-relative so the Snakemake DAG cache and the DVC
lock signatures are preserved; use their `*_REL` string forms at Snakemake
boundaries.

Env vars:
  ATLAS_RAW_DATA    -> RAW_DATA        (e.g. Q:\\ATLAS_raw_data)
  ATLAS_CBAM_DATA   -> CBAM_DATA       (defaults to <RAW_DATA>/CBAM_data when only
                                        ATLAS_RAW_DATA is set)
  ATLAS_TRADE_REPO  -> ATLAS_TRADE     (sibling repo receiving model_inputs copies)
"""

import os
from pathlib import Path

import yaml

# config/paths.py -> parents[1] == repo root
REPO_ROOT = Path(__file__).resolve().parents[1]


def _yaml_paths():
    """Read the ``paths:`` block from config.yaml (defaults only)."""
    try:
        with open(REPO_ROOT / "config.yaml", encoding="utf-8") as f:
            return (yaml.safe_load(f) or {}).get("paths", {}) or {}
    except FileNotFoundError:
        return {}


_cfg = _yaml_paths()


def _resolve(value) -> Path:
    """Absolute env/drive-letter values pass through verbatim; relative rebase onto repo root.

    Deliberately does NOT call ``.resolve()``: on Windows a mapped network drive
    (e.g. ``Q:``) would otherwise be rewritten to its raw UNC target, which is
    less reliable than the drive letter. ``REPO_ROOT`` is already absolute, so
    rebased relative paths are absolute too.
    """
    p = Path(value)
    return p if p.is_absolute() else (REPO_ROOT / p)


def _root(env_var, cfg_key, default_rel) -> Path:
    """Relocatable root: env var > config.yaml > in-repo default (absolute, verbatim)."""
    return _resolve(os.environ.get(env_var) or _cfg.get(cfg_key) or default_rel)


def _in_repo(cfg_key, default_rel):
    """In-repo root: repo-relative POSIX string default (kept out of env for DAG/DVC stability)."""
    return str(_cfg.get(cfg_key) or default_rel).replace("\\", "/")


# --- relocatable roots (absolute Path) -------------------------------------
RAW_DATA = _root("ATLAS_RAW_DATA", "raw_data", "data/raw_data")

if os.environ.get("ATLAS_CBAM_DATA"):
    CBAM_DATA = _resolve(os.environ["ATLAS_CBAM_DATA"])
elif os.environ.get("ATLAS_RAW_DATA"):
    CBAM_DATA = RAW_DATA / "CBAM_data"
else:
    CBAM_DATA = _resolve(_cfg.get("cbam_data") or "data/cbam_data")

# Sibling repo: keep the default relative (POSIX) so output strings stay
# "../ATLAS-Trade/..." (DVC/DAG safe); absolute only when the env var is set.
_atlas_env = os.environ.get("ATLAS_TRADE_REPO")
if _atlas_env:
    ATLAS_TRADE = _resolve(_atlas_env)
else:
    ATLAS_TRADE = Path(_cfg.get("atlas_trade_repo") or "../ATLAS-Trade")
# folder in which ATLAS-Trade reads its model inputs (exact case: Linux is case-sensitive)
ATLAS_TRADE_MODEL_INPUTS = ATLAS_TRADE / "data" / "model_inputs"

# --- in-repo roots (repo-relative string + absolute Path sibling) ----------
PROCESSED_DATA_REL = _in_repo("processed_data", "data/processed_data")
MODEL_INPUTS_REL = _in_repo("model_inputs", "data/model_inputs")
VISUALISATION_REL = _in_repo("visualisation", "data/data_visualisation")
LOGS_REL = _in_repo("logs", "logs")

PROCESSED_DATA = REPO_ROOT / PROCESSED_DATA_REL
MODEL_INPUTS = REPO_ROOT / MODEL_INPUTS_REL
VISUALISATION = REPO_ROOT / VISUALISATION_REL
LOGS = REPO_ROOT / LOGS_REL

# --- named datasets (the ONLY place path fragments live) -------------------
BACI_HS92 = RAW_DATA / "BACI_HS92_V202601"
BACI_HS96 = RAW_DATA / "BACI_HS96_V202601"
BACI_TARIFFS = RAW_DATA / "BACI_mmhs6"
UNCTAD_TRANSPORT = RAW_DATA / "UNCTAD_Transport_Costs"
OECD_ITIC_BULK = RAW_DATA / "OECD_ITIC2026_bulkfile.csv"
WORLDSTEEL = RAW_DATA / "World_Steel"
TRACE_INPUT = RAW_DATA / "TRACE_supply_curves_steel_hbi"
STEEL_IQ_INPUT = RAW_DATA / "Steel-iq_cost_curves"
GSCT_INPUT_EXCEL = RAW_DATA / "gsct" / "GSCT_March_2022.xlsx"
REMIND_INPUT = RAW_DATA / "REMIND_steel_demands"
REMIND_MR_DRIVERS = RAW_DATA / "REMIND_MR_DRIVERS"
MIC3_INPUT = RAW_DATA / "MIC3"
GEM_TRACKER = RAW_DATA / "GEM_iron_steel_tracker"
OECD_STEEL_CAPACITY = RAW_DATA / "OECD_steel_capacity"
if os.environ.get("ATLAS_MFA_INPUT_DIRECTORY"):
    MFA_INPUT_DIRECTORY = Path(os.environ["ATLAS_MFA_INPUT_DIRECTORY"])
else:
    MFA_INPUT_DIRECTORY = RAW_DATA / "REMIND_MFA"

CBAM_CO2 = CBAM_DATA / "CO2_steel_intensities_CBAM_benchmarks.csv"
ETS_PRICE = CBAM_DATA / "EU-ETS-price_projections.xlsx"
ETS_CBAM_FACTOR = CBAM_DATA / "free-allocations-cbam-factor.xlsx"

# Region mapping written into processed_data by A_1 (consumed by several modules).
REGION_MAP_RAW = PROCESSED_DATA / "Remind_H12_unm49_iso3_region_mapping.csv"
