"""HTTP interface for forcing data and JULES results.

Data in:
    GET  /api/inputs/forcing?path=
    POST /api/runs

Results out:
    GET  /api/runs
    GET  /api/runs/{id}
    GET  /api/runs/{id}/log
    GET  /api/runs/{id}/outputs
    GET  /api/runs/{id}/outputs/{variable}
    GET  /api/runs/{id}/charts
    GET  /api/runs/{id}/charts/{variable}
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .inputs import inspect_forcing
from .outputs import list_outputs, read_chart, read_charts, read_series
from .runs import (
    case_dir,
    create_and_start,
    list_runs,
    read_status,
    register_builtin,
    tail_log,
)
from .settings import (
    BUILTIN_RUN_DIR,
    DEFAULT_DATA_END,
    DEFAULT_DATA_START,
    DEFAULT_FORCING,
    DEFAULT_RUN_END,
    DEFAULT_RUN_START,
)

INDEX_HTML = (Path(__file__).resolve().parent / "index.html").read_text()


class JulesHandler(BaseHTTPRequestHandler):
    server_version = "jules-app/0.1"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send(INDEX_HTML, 200, "text/html; charset=utf-8")
            return
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        query = parse_qs(parsed.query)
        try:
            body, code = self._get(parts, query)
        except FileNotFoundError as exc:
            body, code = {"error": str(exc)}, 404
        except (KeyError, IndexError, ValueError) as exc:
            body, code = {"error": str(exc)}, 400
        except Exception as exc:  # noqa: BLE001
            body, code = {"error": str(exc)}, 500
        self._send(body, code)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        try:
            payload = self._read_json()
            body, code = self._post(parts, payload)
        except FileExistsError as exc:
            body, code = {"error": str(exc)}, 409
        except FileNotFoundError as exc:
            body, code = {"error": str(exc)}, 404
        except (KeyError, ValueError) as exc:
            body, code = {"error": str(exc)}, 400
        except Exception as exc:  # noqa: BLE001
            body, code = {"error": str(exc)}, 500
        self._send(body, code)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[jules-app] {self.address_string()} {fmt % args}")

    def _get(self, parts: list[str], query: dict) -> tuple[dict | str, int]:
        if parts == ["api", "health"]:
            return {"status": "ok"}, 200
        if parts == ["api", "inputs", "forcing"]:
            path = _one(query, "path")
            return inspect_forcing(Path(path) if path else None), 200
        if parts == ["api", "runs"]:
            return {"runs": list_runs()}, 200
        if len(parts) == 3 and parts[:2] == ["api", "runs"]:
            return read_status(parts[2]), 200
        if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "log":
            lines = int(_one(query, "lines") or 80)
            return {"run_id": parts[2], "log": tail_log(parts[2], lines)}, 200
        if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "charts":
            return read_charts(case_dir(parts[2])), 200
        if len(parts) == 5 and parts[:2] == ["api", "runs"] and parts[3] == "charts":
            return read_chart(case_dir(parts[2]), parts[4]), 200
        if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "outputs":
            return list_outputs(case_dir(parts[2])), 200
        if len(parts) == 5 and parts[:2] == ["api", "runs"] and parts[3] == "outputs":
            tile = _one(query, "tile")
            return read_series(
                case_dir(parts[2]),
                parts[4],
                file_name=_one(query, "file"),
                tile=int(tile) if tile is not None else None,
                start=int(_one(query, "start") or 0),
                limit=int(_one(query, "limit") or 200),
            ), 200
        return {"error": "not found"}, 404

    def _post(self, parts: list[str], payload: dict) -> tuple[dict, int]:
        if parts != ["api", "runs"]:
            return {"error": "not found"}, 404
        forcing = Path(payload.get("forcing") or DEFAULT_FORCING)
        status = create_and_start(
            run_id=str(payload["run_id"]),
            forcing=forcing,
            data_start=str(payload.get("data_start") or DEFAULT_DATA_START),
            data_end=str(payload.get("data_end") or DEFAULT_DATA_END),
            run_start=str(payload.get("run_start") or DEFAULT_RUN_START),
            run_end=str(payload.get("run_end") or DEFAULT_RUN_END),
        )
        return status, 202

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode() or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _send(self, body: dict | str, code: int, content_type: str | None = None) -> None:
        if isinstance(body, str):
            payload = body.encode()
            content_type = content_type or "text/plain; charset=utf-8"
        else:
            payload = json.dumps(body, ensure_ascii=False).encode()
            content_type = content_type or "application/json; charset=utf-8"
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    if BUILTIN_RUN_DIR.is_dir():
        register_builtin("kcl_default", BUILTIN_RUN_DIR)
    httpd = ThreadingHTTPServer((host, port), JulesHandler)
    print(f"jules-app listening on http://{host}:{port}")
    print("  GET  /api/inputs/forcing")
    print("  POST /api/runs")
    print("  GET  /api/runs/{id}/outputs/{variable}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        httpd.server_close()


def _one(query: dict, key: str) -> str | None:
    values = query.get(key)
    if not values:
        return None
    return values[0]
