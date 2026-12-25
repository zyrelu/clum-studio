#!/bin/sh
# Container entrypoint for the land-surface studio.
# Creates the mounted data dirs, seeds the bundled example datasets into an
# empty dataset volume, warns about missing assets, then runs serve.py.
set -eu

STUDIO_LIBRARY_DIR="${STUDIO_LIBRARY_DIR:-/data/library}"
STUDIO_DATA_DIR="${STUDIO_DATA_DIR:-/data/datasets}"
USURF_DIR="${USURF_DIR:-/data/usurf}"
JULES_APP_CASES="${JULES_APP_CASES:-/data/cases}"
STUDIO_DATASETS_SEED="${STUDIO_DATASETS_SEED:-/opt/clmu/datasets-seed}"
export STUDIO_LIBRARY_DIR STUDIO_DATA_DIR USURF_DIR JULES_APP_CASES

mkdir -p "$STUDIO_LIBRARY_DIR" "$STUDIO_DATA_DIR" "$USURF_DIR" "$JULES_APP_CASES"

# Copy the example datasets only into an empty volume, so restarts keep uploads.
if [ -d "$STUDIO_DATASETS_SEED" ] && [ "$STUDIO_DATASETS_SEED" != "$STUDIO_DATA_DIR" ]; then
  if [ -z "$(ls -A "$STUDIO_DATA_DIR" 2>/dev/null || true)" ]; then
    cp -a "$STUDIO_DATASETS_SEED"/. "$STUDIO_DATA_DIR"/
    echo "[studio] seeded example datasets into $STUDIO_DATA_DIR"
  fi
fi

if [ ! -f "${JULES_EXE:-/opt/jules/bin/jules.exe}" ]; then
  echo "[studio] warning: jules.exe not found at ${JULES_EXE:-/opt/jules/bin/jules.exe}; JULES modes are disabled" >&2
fi

for layer in HT_ROOF CANYON_HWR WTLUNIT_ROOF WTROAD_PERV; do
  if [ ! -f "$USURF_DIR/$layer.tif" ]; then
    echo "[studio] warning: $USURF_DIR/$layer.tif not found; CLMU globe runs need all four U-Surf layers" >&2
    break
  fi
done

exec python3 "$@"
