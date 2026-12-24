"""Command line for the JULES app.

Examples:
    jules-app serve
    jules-app input
    jules-app output --run-id kcl_default --var t1p5m_gb --limit 3
    jules-app run --run-id demo --run-start '2012-04-01 00:00:00' \\
        --run-end '2012-04-02 00:00:00'
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .inputs import inspect_forcing
from .outputs import list_outputs, read_series
from .runs import case_dir, create_and_start, register_builtin
from .server import serve
from .settings import (
    BUILTIN_RUN_DIR,
    DEFAULT_DATA_END,
    DEFAULT_DATA_START,
    DEFAULT_FORCING,
    DEFAULT_RUN_END,
    DEFAULT_RUN_START,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jules-app")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="start the HTTP interface")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8765)

    input_parser = sub.add_parser("input", help="describe a forcing file")
    input_parser.add_argument("--forcing", type=str, default=str(DEFAULT_FORCING))

    output_parser = sub.add_parser("output", help="read a finished run")
    output_parser.add_argument("--run-id", default="kcl_default")
    output_parser.add_argument("--var", default=None)
    output_parser.add_argument("--file", default=None)
    output_parser.add_argument("--tile", type=int, default=None)
    output_parser.add_argument("--start", type=int, default=0)
    output_parser.add_argument("--limit", type=int, default=5)

    run_parser = sub.add_parser("run", help="prepare a case and start jules.exe")
    run_parser.add_argument("--run-id", required=True)
    run_parser.add_argument("--forcing", default=str(DEFAULT_FORCING))
    run_parser.add_argument("--data-start", default=DEFAULT_DATA_START)
    run_parser.add_argument("--data-end", default=DEFAULT_DATA_END)
    run_parser.add_argument("--run-start", default=DEFAULT_RUN_START)
    run_parser.add_argument("--run-end", default=DEFAULT_RUN_END)

    args = parser.parse_args(argv)
    if BUILTIN_RUN_DIR.is_dir():
        register_builtin("kcl_default", BUILTIN_RUN_DIR)

    if args.command == "serve":
        serve(args.host, args.port)
        return 0
    if args.command == "input":
        print(json.dumps(inspect_forcing(Path(args.forcing)), indent=2))
        return 0
    if args.command == "output":
        if args.var:
            payload = read_series(
                case_dir(args.run_id),
                args.var,
                file_name=args.file,
                tile=args.tile,
                start=args.start,
                limit=args.limit,
            )
        else:
            payload = list_outputs(case_dir(args.run_id))
        print(json.dumps(payload, indent=2))
        return 0
    if args.command == "run":
        status = create_and_start(
            run_id=args.run_id,
            forcing=Path(args.forcing),
            data_start=args.data_start,
            data_end=args.data_end,
            run_start=args.run_start,
            run_end=args.run_end,
        )
        print(json.dumps(status, indent=2))
        print(f"follow with: jules-app output --run-id {args.run_id}", file=sys.stderr)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
