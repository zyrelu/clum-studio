#!/usr/bin/env bash
# Stage the compiled jules.exe and its shared libraries into the studio image
# build context: clmu-studio/containers/studio/native/{bin,lib}.
#
# Usage:
#   bash clmu-studio/containers/studio/stage-native.sh
#   JULES_EXE=/path/jules.exe JULES_LIB=/path/lib bash clmu-studio/containers/studio/stage-native.sh
#
# Defaults follow the README layout: <repo>/jules/build/bin/jules.exe and
# <repo>/urban-climate-bridge/.clmu-native/lib.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
CODE="${CODE:-$(cd "$HERE/../../.." && pwd)}"
EXE="${JULES_EXE:-$CODE/jules/build/bin/jules.exe}"
LIB="${JULES_LIB:-$CODE/urban-climate-bridge/.clmu-native/lib}"
OUT="$HERE/native"

if [ ! -f "$EXE" ]; then
  echo "jules.exe not found: $EXE" >&2
  echo "Build MetOffice/jules first, or set JULES_EXE=/path/to/jules.exe" >&2
  exit 1
fi

rm -rf "$OUT/bin" "$OUT/lib"
mkdir -p "$OUT/bin" "$OUT/lib"
cp "$EXE" "$OUT/bin/jules.exe"
chmod +x "$OUT/bin/jules.exe"

if [ -d "$LIB" ]; then
  cp -a "$LIB"/. "$OUT/lib"/
fi

# Also copy any non-system shared library ldd reports, so the image does not
# depend on the build host's conda prefix.
LD_LIBRARY_PATH="$LIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
python3 - "$OUT/bin/jules.exe" "$OUT/lib" <<'PY'
import os, shutil, subprocess, sys
from pathlib import Path

exe, libdir = Path(sys.argv[1]), Path(sys.argv[2])
try:
    out = subprocess.check_output(["ldd", str(exe)], text=True, env=os.environ.copy())
except (OSError, subprocess.CalledProcessError):
    print("ldd unavailable; keeping the libraries copied from JULES_LIB")
    raise SystemExit(0)

copied = 0
for line in out.splitlines():
    if "=>" not in line:
        continue
    tail = line.split("=>", 1)[1].strip()
    if not tail or tail.startswith("not found"):
        continue
    path = tail.split()[0]
    if path.startswith(("/lib/", "/lib64/", "/usr/lib/")):
        continue
    src = Path(path).resolve()
    dst = libdir / src.name
    if src.is_file() and not dst.is_file():
        shutil.copy2(src, dst)
        copied += 1
print(f"staged jules.exe + {copied} extra shared libraries into {libdir.parent}")
PY

du -sh "$OUT/bin" "$OUT/lib"
