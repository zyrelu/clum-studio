#!/usr/bin/env bash
# Assemble a slim Docker build context for the JULES image.
set -euo pipefail

CODE="${CODE:-/datadisk1/zhangyu/code}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CTX="$HERE/context"
NATIVE="$CODE/urban-climate-bridge/.clmu-native/lib"
EXE="$CODE/jules/build/bin/jules.exe"

rm -rf "$CTX"
mkdir -p "$CTX/jules/bin" "$CTX/jules/lib" "$CTX/engine"

python3 - <<PY
import shutil
from pathlib import Path
import subprocess

exe = Path("$EXE")
libdir = Path("$CTX/jules/lib")
libdir.mkdir(parents=True, exist_ok=True)
seen = set()
out = subprocess.check_output(["ldd", str(exe)], text=True)
for line in out.splitlines():
    if "=>" not in line:
        continue
    path = line.split("=>", 1)[1].strip().split()[0]
    if path.startswith("/lib") or path.startswith("/lib64"):
        continue
    src = Path(path).resolve()
    if not src.is_file() or src in seen:
        continue
    seen.add(src)
    shutil.copy2(src, libdir / src.name)
print(f"copied {len(seen)} shared libraries")
PY

cp "$EXE" "$CTX/jules/bin/jules.exe"
mkdir -p "$CTX/jules/runs"
cp -a "$CODE/jules/runs/kcl_default" "$CTX/jules/runs/kcl_default"
mkdir -p "$CTX/jules/example"
cp -a "$CODE/jules/example/ancillary_data" "$CTX/jules/example/ancillary_data"
cp -a "$CODE/jules/example/initial_state" "$CTX/jules/example/initial_state"
cp -a "$CODE/jules/example/forcing_data" "$CTX/jules/example/forcing_data"

mkdir -p "$CTX/jules_app"
cp -a "$CODE/jules_app/jules_app" "$CTX/jules_app/jules_app"
cp -a "$CODE/jules_app/pyproject.toml" "$CTX/jules_app/" 2>/dev/null || true

cp "$HERE/run.py" "$CTX/engine/run.py"
cp "$HERE/schema.json" "$CTX/engine/schema.json"
cp "$HERE/../mcp_stdio.py" "$CTX/engine/mcp_stdio.py"
cp -a "$HERE/example" "$CTX/engine/example"
cp "$HERE/Dockerfile" "$CTX/Dockerfile"

cat > "$CTX/.dockerignore" <<'EOF'
**/.venv
**/__pycache__
**/*.pyc
**/cases
**/.git
EOF

echo "staged $CTX"
du -sh "$CTX" "$CTX/jules/lib" "$CTX/jules/bin"
