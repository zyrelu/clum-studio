"""Run jules.exe and record the exit status for one case directory.

Started as a detached process so the HTTP request can return immediately.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .runs import update_status
from .settings import CONDA_LIB, JULES_EXE


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: python -m jules_app.worker CASE_DIR", file=sys.stderr)
        return 2
    case = Path(args[0])
    update_status(case, pid=os.getpid(), status="running")
    env = os.environ.copy()
    lib = str(CONDA_LIB)
    env["LD_LIBRARY_PATH"] = lib + (
        os.pathsep + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else ""
    )
    log_path = case / "run.log"
    with log_path.open("w") as log:
        completed = subprocess.run(
            [str(JULES_EXE), "namelists"],
            cwd=case,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            check=False,
        )
    ok = completed.returncode == 0
    update_status(
        case,
        status="succeeded" if ok else "failed",
        returncode=completed.returncode,
        pid=None,
        finished=True,
        message="" if ok else "jules.exe exited with a non-zero status",
    )
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
