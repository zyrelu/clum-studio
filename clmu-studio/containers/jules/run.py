#!/usr/bin/env python3
"""JULES point runner: /case in, /case/output out, plus MCP stdio."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = Path(os.environ.get("JULES_APP", "/opt/jules_app"))
for folder in (APP, ROOT, ROOT.parent, ROOT.parent.parent / "containers"):
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from jules_app.inputs import inspect_forcing  # noqa: E402
from jules_app.namelist import JULES_MODES, apply_urban_surface, map_urban_surface  # noqa: E402
from jules_app.outputs import list_outputs, read_series  # noqa: E402
from jules_app.runs import run_blocking  # noqa: E402
from jules_app.settings import DEFAULT_FORCING  # noqa: E402

SCHEMA_PATH = ROOT / "schema.json"
CASE_DIR = Path(os.environ.get("CASE_DIR", "/case"))
DEFAULTS = {
    "mode": "urban_heat",
    "run_id": "case",
    "data_start": "2011-03-01 00:00:00",
    "data_end": "2014-02-01 00:00:00",
    "run_start": "2012-04-01 00:00:00",
    "run_end": "2012-04-02 00:00:00",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jules")
    parser.add_argument("--case", default=str(CASE_DIR))
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="prepare namelists if needed and run jules.exe")
    sub.add_parser("schema", help="print the input/output contract")
    sub.add_parser("inspect", help="describe forcing.nc")
    sub.add_parser("mcp", help="speak MCP over stdin/stdout")
    patch = sub.add_parser("patch-namelist", help="change one namelist assignment")
    patch.add_argument("file")
    patch.add_argument("key")
    patch.add_argument("value")
    args = parser.parse_args(argv)
    case = Path(args.case)
    command = args.command or "run"
    if command == "schema":
        print(json.dumps(_schema(), indent=2))
        return 0
    if command == "inspect":
        print(json.dumps(inspect_case(case), indent=2))
        return 0
    if command == "patch-namelist":
        print(json.dumps(patch_namelist(case, args.file, args.key, args.value), indent=2))
        return 0
    if command == "mcp":
        return _mcp()
    status = run_case(case)
    print(json.dumps(status, indent=2, default=str))
    return 0 if status.get("status") == "succeeded" else 1


def run_case(case: Path, extra: dict | None = None) -> dict:
    config = _load_config(case)
    if extra:
        config.update({k: v for k, v in extra.items() if v is not None and k != "surface"})
        if extra.get("surface"):
            merged = dict(config.get("surface") or {})
            merged.update(extra["surface"])
            config["surface"] = merged
    forcing = _forcing_path(case, config)
    return run_blocking(
        run_id=str(config.get("run_id") or "case"),
        forcing=forcing,
        data_start=str(config["data_start"]),
        data_end=str(config["data_end"]),
        run_start=str(config["run_start"]),
        run_end=str(config["run_end"]),
        mode=str(config.get("mode") or "urban_heat"),
        surface=config.get("surface") or None,
        case_path=case,
        reset_namelists=bool(config.get("reset_namelists")),
    )


def inspect_case(case: Path) -> dict:
    config = _load_config(case)
    forcing = _forcing_path(case, config)
    info = inspect_forcing(forcing)
    info["engine"] = "jules"
    info["case"] = str(case)
    info["config"] = {k: config.get(k) for k in DEFAULTS}
    info["surface"] = map_urban_surface(config.get("surface") or {})
    info["namelists"] = sorted(p.name for p in (case / "namelists").glob("*.nml")) if (case / "namelists").is_dir() else []
    return info


def patch_namelist(case: Path, filename: str, key: str, value: str) -> dict:
    namelists = case / "namelists"
    path = (namelists / filename).resolve()
    if namelists.resolve() not in path.parents and path.parent != namelists.resolve():
        raise ValueError("namelist must stay inside /case/namelists")
    if not path.is_file():
        raise FileNotFoundError(path)
    quoted = not re.match(r"^(\.true\.|\.false\.|-?\d)", value.strip(), re.I)
    raw = value.strip().strip("'").strip('"')
    text = path.read_text()
    rendered = f"{key}='{raw}'" if quoted else f"{key}={raw}"
    updated, count = re.subn(rf"(?m)^(\s*){re.escape(key)}\s*=\s*.*$", rf"\1{rendered}", text, count=1)
    if count != 1:
        raise ValueError(f"{key} was not found in {filename}")
    path.write_text(updated)
    return {"file": filename, "key": key, "value": raw}


def apply_surface_only(case: Path, surface: dict) -> dict:
    namelists = case / "namelists"
    if not namelists.is_dir():
        raise FileNotFoundError("no namelists yet; run once or copy a template")
    return apply_urban_surface(namelists, surface)


def _load_config(case: Path) -> dict:
    config = dict(DEFAULTS)
    for name in ("config.json", "input.json"):
        path = case / name
        if path.is_file():
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError(name + " must be a JSON object")
            config.update(data)
    surface_path = case / "surface.json"
    surface = dict(config.get("surface") or {})
    if surface_path.is_file():
        extra = json.loads(surface_path.read_text())
        if isinstance(extra, dict):
            surface.update(extra)
    config["surface"] = surface
    return config


def _forcing_path(case: Path, config: dict) -> Path:
    name = str(config.get("forcing") or "forcing.nc")
    mounted = case / Path(name).name
    if mounted.is_file():
        return mounted
    baked = Path(os.environ.get("JULES_DEFAULT_FORCING", str(DEFAULT_FORCING)))
    if baked.is_file():
        return baked
    raise FileNotFoundError("forcing.nc is missing from the case directory")


def _schema() -> dict:
    if SCHEMA_PATH.is_file():
        payload = json.loads(SCHEMA_PATH.read_text())
    else:
        payload = {"engine": "jules"}
    payload["modes"] = {key: item["summary"] for key, item in JULES_MODES.items()}
    return payload


def _mcp() -> int:
    from mcp_stdio import serve

    tools = [
        {
            "name": "jules_schema",
            "description": "Input/output contract for the JULES point image: namelists, surface, NetCDF forcing, outputs.",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "jules_inspect_forcing",
            "description": "Summarise /case/forcing.nc (or the baked-in KCL ERA5 file) without running JULES.",
            "inputSchema": {"type": "object", "properties": {"case": {"type": "string"}}},
        },
        {
            "name": "jules_run",
            "description": "Run point JULES. Optional surface, mode, and run window override /case/config.json.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "case": {"type": "string"},
                    "mode": {"type": "string", "enum": list(JULES_MODES)},
                    "run_start": {"type": "string"},
                    "run_end": {"type": "string"},
                    "surface": {"type": "object"},
                    "reset_namelists": {"type": "boolean"},
                },
            },
        },
        {
            "name": "jules_patch_namelist",
            "description": "Change one assignment in /case/namelists/<file>.",
            "inputSchema": {
                "type": "object",
                "required": ["file", "key", "value"],
                "properties": {
                    "case": {"type": "string"},
                    "file": {"type": "string"},
                    "key": {"type": "string"},
                    "value": {"type": "string"},
                },
            },
        },
        {
            "name": "jules_read_output",
            "description": "Read a JULES output variable as JSON after a successful run.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "case": {"type": "string"},
                    "variable": {"type": "string", "default": "t1p5m_gb"},
                    "limit": {"type": "integer", "default": 48},
                },
            },
        },
    ]

    def schema_tool(_args: dict) -> dict:
        return _schema()

    def inspect_tool(args: dict) -> dict:
        return inspect_case(Path(args.get("case") or CASE_DIR))

    def run_tool(args: dict) -> dict:
        case = Path(args.get("case") or CASE_DIR)
        extra = {k: args[k] for k in ("mode", "run_start", "run_end", "reset_namelists", "surface") if k in args}
        return run_case(case, extra or None)

    def patch_tool(args: dict) -> dict:
        return patch_namelist(
            Path(args.get("case") or CASE_DIR),
            str(args["file"]),
            str(args["key"]),
            str(args["value"]),
        )

    def output_tool(args: dict) -> dict:
        case = Path(args.get("case") or CASE_DIR)
        variable = str(args.get("variable") or "")
        if not variable:
            return list_outputs(case)
        return read_series(case, variable, limit=int(args.get("limit") or 48))

    serve("jules-point", "1.0", tools, {
        "jules_schema": schema_tool,
        "jules_inspect_forcing": inspect_tool,
        "jules_run": run_tool,
        "jules_patch_namelist": patch_tool,
        "jules_read_output": output_tool,
    })
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        raise SystemExit(1) from exc
