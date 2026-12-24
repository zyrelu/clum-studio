#!/usr/bin/env python3
"""CLMU column runner: /case in, /case/output out, plus MCP stdio."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for folder in (ROOT, ROOT.parent, ROOT.parent.parent):
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from clmu_column import DEFAULTS, PRESETS, simulate  # noqa: E402
from datasets import parse_csv_text  # noqa: E402

SCHEMA_PATH = ROOT / "schema.json"
CASE_DIR = Path(os.environ.get("CASE_DIR", "/case"))
_NML_KEYS = {
    "urban_hac": str,
    "urban_explicit_ac": lambda text: str(text).lower() in {".true.", "true", "1", "yes"},
    "building_temp_method": int,
    "building_humidity_mode": int,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="clmu")
    parser.add_argument("--case", default=str(CASE_DIR), help="case directory (default /case)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="run the column using files in the case directory")
    sub.add_parser("schema", help="print the input/output contract")
    sub.add_parser("inspect", help="describe forcing.csv in the case directory")
    sub.add_parser("mcp", help="speak MCP over stdin/stdout")
    args = parser.parse_args(argv)
    case = Path(args.command and args.case or args.case)
    command = args.command or "run"
    if command == "schema":
        print(json.dumps(_schema(), indent=2))
        return 0
    if command == "inspect":
        print(json.dumps(inspect_case(case), indent=2))
        return 0
    if command == "mcp":
        return _mcp()
    result = run_case(case)
    print(json.dumps({"ok": True, "hours": result["forcing_rows"], "output": str(case / "output")}, indent=2))
    return 0


def run_case(case: Path, extra: dict | None = None) -> dict:
    payload = load_payload(case)
    if extra:
        payload.update(extra)
        if extra.get("surface"):
            payload.update(extra["surface"])
        if extra.get("forcing"):
            payload["forcing"] = extra["forcing"]
    result = simulate(payload)
    out = case / "output"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, indent=2, default=_number))
    (out / "namelist.nml").write_text(result["namelist"])
    _write_hours(out / "hours.csv", result["hours"])
    (out / "surface.txt").write_text(result["surface"] + "\n")
    return result


def load_payload(case: Path) -> dict:
    payload: dict = {}
    for name in ("config.json", "input.json", "surface.json"):
        path = case / name
        if path.is_file():
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError(name + " must be a JSON object")
            if name == "surface.json" or "surface" not in data:
                payload.update(data)
            else:
                payload.update({k: v for k, v in data.items() if k != "surface"})
                if isinstance(data.get("surface"), dict):
                    payload.update(data["surface"])
    nml = case / "namelist.nml"
    if nml.is_file():
        payload.update(_parse_clmu_namelist(nml.read_text()))
    csv_path = case / "forcing.csv"
    if csv_path.is_file():
        payload["forcing"] = parse_csv_text(csv_path.read_text(encoding="utf-8-sig"))
    elif isinstance(payload.get("forcing"), list):
        pass
    return payload


def inspect_case(case: Path) -> dict:
    csv_path = case / "forcing.csv"
    rows = parse_csv_text(csv_path.read_text(encoding="utf-8-sig")) if csv_path.is_file() else []
    payload = load_payload(case)
    return {
        "engine": "clmu",
        "case": str(case),
        "n_forcing": len(rows),
        "has_csv": csv_path.is_file(),
        "surface": {key: payload.get(key, DEFAULTS.get(key)) for key in DEFAULTS},
        "presets": {key: item["label"] for key, item in PRESETS.items()},
    }


def _schema() -> dict:
    if SCHEMA_PATH.is_file():
        return json.loads(SCHEMA_PATH.read_text())
    return {"engine": "clmu", "defaults": DEFAULTS}


def _parse_clmu_namelist(text: str) -> dict:
    values = {}
    for key, caster in _NML_KEYS.items():
        match = re.search(rf"(?im)^\s*{re.escape(key)}\s*=\s*(.+?)\s*$", text)
        if not match:
            continue
        raw = match.group(1).split("!")[0].strip().strip(",").strip("'").strip('"')
        values[key] = caster(raw)
    return values


def _write_hours(path: Path, hours: list[dict]) -> None:
    if not hours:
        return
    fields = [
        "hour",
        "t_air_c",
        "t_canyon_c",
        "t_roof_c",
        "t_rural_c",
        "uhi_canyon_c",
        "qh",
        "qe",
        "sw_down",
        "q_ac",
        "wasteheat",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in hours:
            writer.writerow({key: row.get(key, "") for key in fields})


def _number(value):
    if isinstance(value, float):
        return round(value, 6)
    return str(value)


def _mcp() -> int:
    from mcp_stdio import serve

    schema = _schema()
    tools = [
        {
            "name": "clmu_schema",
            "description": "Input/output contract for the CLMU column image: surface JSON, forcing CSV, namelist, outputs.",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "clmu_inspect",
            "description": "Describe the mounted /case forcing and surface files without running.",
            "inputSchema": {"type": "object", "properties": {"case": {"type": "string"}}},
        },
        {
            "name": "clmu_run",
            "description": "Run the CLMU canyon column. Optional surface and forcing override the files in /case.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "case": {"type": "string"},
                    "surface": {"type": "object"},
                    "forcing": {"type": "array", "items": {"type": "object"}},
                },
            },
        },
    ]

    def schema_tool(_args: dict) -> dict:
        return schema

    def inspect_tool(args: dict) -> dict:
        return inspect_case(Path(args.get("case") or CASE_DIR))

    def run_tool(args: dict) -> dict:
        case = Path(args.get("case") or CASE_DIR)
        extra = {}
        if args.get("surface"):
            extra["surface"] = args["surface"]
        if args.get("forcing"):
            extra["forcing"] = args["forcing"]
        result = run_case(case, extra or None)
        return {
            "hours": result["forcing_rows"],
            "params": result["params"],
            "noon": result["noon"],
            "output": str(case / "output"),
            "namelist": result["namelist"],
        }

    serve("clmu-column", "1.0", tools, {
        "clmu_schema": schema_tool,
        "clmu_inspect": inspect_tool,
        "clmu_run": run_tool,
    })
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        raise SystemExit(1) from exc
