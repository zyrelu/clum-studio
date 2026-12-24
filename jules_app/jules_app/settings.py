"""Paths for the installed JULES tree and the jules conda environment."""

from __future__ import annotations

import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = APP_ROOT.parent
JULES_ROOT = Path(
    os.environ.get("JULES_ROOT", CODE_ROOT / "jules")
).resolve()
JULES_EXE = Path(
    os.environ.get("JULES_EXE", JULES_ROOT / "build" / "bin" / "jules.exe")
).resolve()
TEMPLATE_NAMELISTS = JULES_ROOT / "runs" / "kcl_default" / "namelists"
DEFAULT_FORCING = (
    JULES_ROOT
    / "example"
    / "forcing_data"
    / "UK-KingsCollege_era5_ml134_point_forcing_201103-201401.nc"
)
BUILTIN_RUN_DIR = JULES_ROOT / "runs" / "kcl_default"
CASES_DIR = Path(os.environ.get("JULES_APP_CASES", APP_ROOT / "cases")).resolve()
CONDA_LIB = Path(
    os.environ.get("JULES_LIB", CODE_ROOT / "urban-climate-bridge" / ".clmu-native" / "lib")
)

DEFAULT_DATA_START = "2011-03-01 00:00:00"
DEFAULT_DATA_END = "2014-02-01 00:00:00"
DEFAULT_RUN_START = "2012-04-01 00:00:00"
DEFAULT_RUN_END = "2014-01-01 00:00:00"
