"""Create a case, launch jules.exe, and track the run on disk."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .namelist import prepare_case
from .settings import APP_ROOT, CASES_DIR, JULES_EXE

RUN_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def case_dir(run_id: str) -> Path:
    _check_run_id(run_id)
    return CASES_DIR / run_id


def list_runs() -> list[dict]:
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    runs = []
    for path in sorted(CASES_DIR.iterdir()):
        if (path / "status.json").is_file():
            runs.append(read_status(path.name))
    return runs


def read_status(run_id: str) -> dict:
    path = case_dir(run_id) / "status.json"
    if not path.is_file():
        raise FileNotFoundError(f"unknown run {run_id}")
    status = json.loads(path.read_text())
    _refresh_process(status)
    return status


def create_and_start(
    *,
    run_id: str,
    forcing: Path,
    data_start: str,
    data_end: str,
    run_start: str,
    run_end: str,
    mode: str = "urban_heat",
    surface: dict | None = None,
) -> dict:
    _check_run_id(run_id)
    for label, value in (
        ("data_start", data_start),
        ("data_end", data_end),
        ("run_start", run_start),
        ("run_end", run_end),
    ):
        if not STAMP_RE.match(value):
            raise ValueError(f"{label} must look like '2012-04-01 00:00:00'")
    if run_end <= run_start:
        raise ValueError("run_end must be later than run_start")
    if data_end <= data_start:
        raise ValueError("data_end must be later than data_start")
    if not JULES_EXE.is_file():
        raise FileNotFoundError(f"jules.exe missing: {JULES_EXE}")

    target = case_dir(run_id)
    if target.exists():
        raise FileExistsError(f"run {run_id} already exists")

    prepare_case(
        target,
        run_id=run_id,
        forcing=forcing,
        data_start=data_start,
        data_end=data_end,
        run_start=run_start,
        run_end=run_end,
        mode=mode,
        surface=surface,
    )
    status = {
        "run_id": run_id,
        "status": "running",
        "created": _now(),
        "started": _now(),
        "finished": None,
        "returncode": None,
        "pid": None,
        "forcing": str(forcing.resolve()),
        "data_start": data_start,
        "data_end": data_end,
        "run_start": run_start,
        "run_end": run_end,
        "mode": mode,
        "surface": surface or {},
        "case_dir": str(target),
        "log": "run.log",
        "message": "",
    }
    _write_status(target, status)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    worker_log = (target / "worker.log").open("w")
    try:
        subprocess.Popen(
            [sys.executable, "-m", "jules_app.worker", str(target)],
            start_new_session=True,
            stdout=worker_log,
            stderr=subprocess.STDOUT,
            env=env,
        )
    finally:
        worker_log.close()
    return read_status(run_id)


def run_blocking(
    *,
    run_id: str,
    forcing: Path,
    data_start: str,
    data_end: str,
    run_start: str,
    run_end: str,
    mode: str = "urban_heat",
    surface: dict | None = None,
    case_path: Path | None = None,
    reset_namelists: bool = False,
) -> dict:
    """Prepare a case and wait until ``jules.exe`` finishes."""
    _check_run_id(run_id)
    for label, value in (
        ("data_start", data_start),
        ("data_end", data_end),
        ("run_start", run_start),
        ("run_end", run_end),
    ):
        if not STAMP_RE.match(value):
            raise ValueError(f"{label} must look like '2012-04-01 00:00:00'")
    if run_end <= run_start:
        raise ValueError("run_end must be later than run_start")
    if data_end <= data_start:
        raise ValueError("data_end must be later than data_start")
    if not JULES_EXE.is_file():
        raise FileNotFoundError(f"jules.exe missing: {JULES_EXE}")

    target = Path(case_path).resolve() if case_path else case_dir(run_id)
    namelists = target / "namelists"
    if reset_namelists and namelists.is_dir():
        shutil.rmtree(namelists)
    if target.exists() and not case_path and namelists.is_dir():
        raise FileExistsError(f"run {run_id} already exists")

    prepare_case(
        target,
        run_id=run_id,
        forcing=forcing,
        data_start=data_start,
        data_end=data_end,
        run_start=run_start,
        run_end=run_end,
        mode=mode,
        surface=surface,
        exist_ok=True,
    )
    status = {
        "run_id": run_id,
        "status": "running",
        "created": _now(),
        "started": _now(),
        "finished": None,
        "returncode": None,
        "pid": os.getpid(),
        "forcing": str(forcing.resolve()),
        "data_start": data_start,
        "data_end": data_end,
        "run_start": run_start,
        "run_end": run_end,
        "mode": mode,
        "surface": surface or {},
        "case_dir": str(target),
        "log": "run.log",
        "message": "",
    }
    _write_status(target, status)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    completed = subprocess.run(
        [sys.executable, "-m", "jules_app.worker", str(target)],
        cwd=str(APP_ROOT),
        env=env,
        check=False,
    )
    if completed.returncode != 0 and (target / "status.json").is_file():
        current = json.loads((target / "status.json").read_text())
        if current.get("status") == "running":
            current["status"] = "failed"
            current["returncode"] = completed.returncode
            current["finished"] = _now()
            current["message"] = "jules.exe exited with a non-zero status"
            _write_status(target, current)
    payload = json.loads((target / "status.json").read_text())
    payload["output"] = str(target / "output")
    return payload


def tail_log(run_id: str, lines: int = 80) -> str:
    path = case_dir(run_id) / "run.log"
    if not path.is_file():
        return ""
    content = path.read_text(errors="replace").splitlines()
    return "\n".join(content[-lines:])


def register_builtin(run_id: str, source: Path) -> None:
    """Expose an already finished JULES directory through the same interface."""
    target = case_dir(run_id)
    status_path = target / "status.json"
    if status_path.is_file():
        return
    target.mkdir(parents=True, exist_ok=True)
    output = target / "output"
    if not output.exists():
        output.symlink_to(source / "output", target_is_directory=True)
    status = {
        "run_id": run_id,
        "status": "succeeded",
        "created": _now(),
        "started": None,
        "finished": _now(),
        "returncode": 0,
        "pid": None,
        "forcing": None,
        "data_start": None,
        "data_end": None,
        "run_start": None,
        "run_end": None,
        "case_dir": str(target),
        "log": None,
        "message": f"linked existing output from {source}",
    }
    _write_status(target, status)


def update_status(target: Path, **fields) -> dict:
    """Merge fields into ``status.json``. ``finished=True`` stamps the time."""
    path = target / "status.json"
    status = json.loads(path.read_text())
    if status.get("status") in {"succeeded", "failed"} and fields.get("status") == "running":
        return status
    if fields.get("finished") is True:
        fields["finished"] = _now()
    status.update(fields)
    _write_status(target, status)
    return status


def _refresh_process(status: dict) -> dict:
    if status.get("status") != "running":
        return status
    pid = status.get("pid")
    if pid and _alive(int(pid)):
        return status
    if not pid:
        worker = Path(status["case_dir"]) / "worker.log"
        if not worker.is_file() or worker.stat().st_size == 0:
            return status
    status["status"] = "failed"
    status["finished"] = _now()
    status["pid"] = None
    status["message"] = "worker exited before recording a result"
    _write_status(Path(status["case_dir"]), status)
    return status


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _write_status(target: Path, status: dict) -> None:
    path = target / "status.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(path)


def _check_run_id(run_id: str) -> None:
    if not RUN_ID_RE.match(run_id):
        raise ValueError(
            "run_id must start with a letter and contain only letters, digits, _ or -"
        )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
