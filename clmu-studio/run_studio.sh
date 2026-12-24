#!/bin/bash
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
CODE="$(cd "$ROOT/.." && pwd)"
export JULES_ROOT="${JULES_ROOT:-$CODE/jules}"
export JULES_APP="${JULES_APP:-$CODE/jules_app}"
export JULES_LIB="${JULES_LIB:-$CODE/urban-climate-bridge/.clmu-native/lib}"
export JULES_EXE="${JULES_EXE:-$JULES_ROOT/build/bin/jules.exe}"
export LD_LIBRARY_PATH="${JULES_LIB}:${LD_LIBRARY_PATH:-}"
export PYTHONPATH="${JULES_APP}:${PYTHONPATH:-}"
PYTHON="$ROOT/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
  echo "Missing $PYTHON — create it with: $ROOT/.venv/bin/python -m pip install numpy netCDF4 xarray" >&2
  exit 1
fi
exec "$PYTHON" "$ROOT/serve.py"
