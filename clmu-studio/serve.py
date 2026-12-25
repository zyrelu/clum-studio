#!/usr/bin/env python3
"""English studio for the CLMU column and JULES point runs."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from datetime import datetime, timedelta
from email import message_from_bytes
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
CODE = ROOT.parent
JULES_APP = Path(os.environ.get("JULES_APP", CODE / "jules_app"))
JULES_ROOT = Path(os.environ.get("JULES_ROOT", CODE / "jules"))
NATIVE_LIB = Path(os.environ.get("JULES_LIB", CODE / "urban-climate-bridge" / ".clmu-native" / "lib"))
os.environ.setdefault("JULES_ROOT", str(JULES_ROOT))
os.environ.setdefault("JULES_EXE", str(JULES_ROOT / "build" / "bin" / "jules.exe"))
os.environ.setdefault("JULES_LIB", str(NATIVE_LIB))
os.environ["PYTHONPATH"] = str(JULES_APP) + os.pathsep + os.environ.get("PYTHONPATH", "")
if NATIVE_LIB.is_dir():
    os.environ["LD_LIBRARY_PATH"] = str(NATIVE_LIB) + os.pathsep + os.environ.get("LD_LIBRARY_PATH", "")
sys.path.insert(0, str(JULES_APP))

from clmu_column import DEFAULTS, PRESETS, simulate, version_info
from datasets import list_datasets, load_csv, resolve, save_upload, DATA_DIR
from intent import interpret
from workflow import run_workflow
from places import catalog, locate, search
from library import list_library, LIBRARY as STUDIO_LIBRARY
from scales import SCALES, run_globe
from api_keys import KeyRequired, list_sources, save_secret, source_info
from workbench import forcing_series, list_surface_sets, present_surface_set, save_surface_set
from usurf import USURF_DIR, available as usurf_available
from jules_app.inputs import inspect_forcing
from jules_app.namelist import JULES_MODES
from jules_app.outputs import read_charts
from jules_app.runs import (
    case_dir,
    create_and_start,
    list_runs,
    read_status,
    register_builtin,
    tail_log,
)
from jules_app.settings import BUILTIN_RUN_DIR, CASES_DIR, JULES_EXE

STATIC = ROOT / "static"
INDEX = STATIC / "index.html"
WINDOWS = {"1d": 1, "7d": 7, "30d": 30}
STAMP = "%Y-%m-%d %H:%M:%S"
PORT = int(os.environ.get("PORT") or "8765")
MODES = [
    {
        "id": "clmu",
        "engine": "clmu",
        "label": "CLMU column",
        "summary": "Instant urban-canyon diagnostic from CTSM ctsm5.4.069. Open-Meteo ERA5 forcing fetched by this server, or clear-sky weather.",
    },
    {
        "id": "urban_heat",
        "engine": "jules",
        "label": "JULES urban + heat",
        "summary": JULES_MODES["urban_heat"]["summary"],
    },
    {
        "id": "urban_fabric",
        "engine": "jules",
        "label": "JULES urban fabric",
        "summary": JULES_MODES["urban_fabric"]["summary"],
    },
    {
        "id": "urban_simple",
        "engine": "jules",
        "label": "JULES simple urban",
        "summary": JULES_MODES["urban_simple"]["summary"],
    },
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        print("[studio]", fmt % args, flush=True)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            return
        if path.startswith("/assets/"):
            target = (STATIC / path.removeprefix("/assets/")).resolve()
            if STATIC.resolve() not in target.parents or not target.is_file():
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            kinds = {
                ".js": "text/javascript; charset=utf-8",
                ".json": "application/json; charset=utf-8",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
            }
            kind = kinds.get(target.suffix, "text/plain; charset=utf-8")
            cache = "public, max-age=600" if target.suffix in {".jpg", ".jpeg", ".png", ".json"} else "no-store"
            self._send(200, target.read_bytes(), kind, cache)
            return
        parts = [unquote(part) for part in path.split("/") if part]
        query = parse_qs(parsed.query)
        try:
            if parts == ["healthz"]:
                body = {
                    "ok": True,
                    "jules_ready": JULES_EXE.is_file(),
                    "usurf_ready": usurf_available(),
                    "paths": {
                        "library": str(STUDIO_LIBRARY),
                        "datasets": str(DATA_DIR),
                        "usurf": str(USURF_DIR),
                        "cases": str(CASES_DIR),
                    },
                }
            elif parts == ["api", "meta"]:
                body = {
                    "version": version_info(),
                    "presets": PRESETS,
                    "defaults": DEFAULTS,
                    "modes": MODES,
                    "datasets": list_datasets(),
                    "surface_sets": list_surface_sets(),
                    "windows": [
                        {"id": "1d", "label": "1 day"},
                        {"id": "7d", "label": "7 days"},
                        {"id": "30d", "label": "30 days"},
                    ],
                    "jules": {
                        "ready": JULES_EXE.is_file(),
                        "exe": str(JULES_EXE),
                    },
                    "forcing_sources": list_sources(),
                }
            elif parts == ["api", "places"]:
                if "lat" in query and "lon" in query:
                    body = locate(query["lat"][0], query["lon"][0])
                elif (query.get("q") or [""])[0].strip():
                    body = {"matches": search(query["q"][0])}
                else:
                    body = {
                        "countries": catalog(),
                        "scales": [{"id": key, "summary": text} for key, text in SCALES.items()],
                    }
            elif parts == ["api", "library"]:
                body = list_library()
            elif parts == ["api", "forcing", "sources"]:
                body = {"sources": list_sources()}
            elif parts == ["api", "datasets"]:
                body = {"datasets": list_datasets()}
            elif parts == ["api", "surface-sets"]:
                mode = (query.get("mode") or ["urban_heat"])[0]
                set_id = (query.get("id") or [""])[0]
                body = {"sets": list_surface_sets()} if not set_id else present_surface_set(set_id, mode)
            elif parts == ["api", "forcing", "series"]:
                dataset_id = (query.get("id") or ["kcl-era5"])[0]
                body = forcing_series(
                    dataset_id,
                    start=(query.get("start") or [None])[0],
                    end=(query.get("end") or [None])[0],
                    max_points=int((query.get("points") or ["480"])[0]),
                )
            elif parts == ["api", "runs"]:
                body = {"runs": list_runs()}
            elif len(parts) == 3 and parts[:2] == ["api", "runs"]:
                body = read_status(parts[2])
            elif len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "log":
                lines = int((query.get("lines") or ["80"])[0])
                body = {"run_id": parts[2], "log": tail_log(parts[2], lines)}
            elif len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "charts":
                body = read_charts(case_dir(parts[2]))
            elif len(parts) == 3 and parts[:2] == ["api", "datasets"] and parts[2] == "inspect":
                dataset_id = (query.get("id") or ["kcl-era5"])[0]
                body = _inspect(dataset_id)
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
        except FileNotFoundError as exc:
            self._json(404, {"error": str(exc)})
            return
        except KeyRequired as exc:
            self._json(401, {"error": str(exc), "needs_key": True, "source": exc.source})
            return
        except (KeyError, ValueError, IndexError) as exc:
            self._json(400, {"error": str(exc)})
            return
        self._json(200, body)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path == "/api/datasets":
                filename, content, dataset_id = _read_upload(self)
                self._json(201, save_upload(filename, content, dataset_id))
                return
            payload = _read_json(self)
            if path == "/api/intent":
                self._json(200, interpret(payload))
                return
            if path == "/api/workflow":
                accept = self.headers.get("Accept") or ""
                stream = "stream=1" in self.path or "ndjson" in accept or "text/event-stream" in accept
                if stream:
                    _stream_workflow(self, payload)
                    return
                self._json(200, run_workflow(payload))
                return
            if path == "/api/keys":
                source = str(payload.get("source") or "")
                info = source_info(source)
                if not info.get("key_name"):
                    raise ValueError(info["label"] + " does not use an API key")
                self._json(200, save_secret(str(info["key_name"]), str(payload.get("key") or "")))
                return
            if path == "/api/globe/run":
                engine = str(payload.get("engine") or payload.get("mode") or "clmu")
                if engine in JULES_MODES:
                    self._json(200, _run_jules_globe(payload, engine))
                    return
                self._json(200, run_globe(payload))
                return
            if path == "/api/surface-sets":
                self._json(201, save_surface_set(payload))
                return
            if path == "/api/simulate":
                if payload.get("dataset_id"):
                    payload["forcing"] = load_csv(str(payload["dataset_id"]))
                self._json(200, simulate(payload))
                return
            if path == "/api/runs":
                self._json(202, _start_jules(payload))
                return
        except FileExistsError as exc:
            self._json(409, {"error": str(exc)})
            return
        except FileNotFoundError as exc:
            self._json(404, {"error": str(exc)})
            return
        except KeyRequired as exc:
            self._json(401, {"error": str(exc), "needs_key": True, "source": exc.source})
            return
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            self._json(400, {"error": str(exc)})
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def _json(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self._send(code, data, "application/json; charset=utf-8")

    def _send(self, code: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)


def _stream_workflow(handler: Handler, payload: dict) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("X-Accel-Buffering", "no")
    handler.end_headers()

    def emit(obj: dict) -> None:
        handler.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
        handler.wfile.flush()

    def on_step(step: dict) -> None:
        emit({"event": "step", **step})

    try:
        body = run_workflow(payload, on_step=on_step)
        emit({"event": "done", "body": body})
    except KeyRequired as exc:
        emit(
            {
                "event": "done",
                "body": {
                    "error": str(exc),
                    "needs_key": True,
                    "source": exc.source,
                    "steps": [],
                },
            }
        )
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        emit({"event": "error", "error": str(exc)})


def _inspect(dataset_id: str) -> dict:
    meta = resolve(dataset_id)
    if meta["kind"] == "csv":
        rows = load_csv(dataset_id)
        return {"dataset": meta, "rows": len(rows), "hour_start": rows[0].get("hour"), "hour_end": rows[-1].get("hour")}
    info = inspect_forcing(Path(meta["path"]))
    info["dataset"] = {"id": meta["id"], "kind": meta["kind"], "label": meta["label"]}
    return info


def _run_jules_globe(payload: dict, mode: str) -> dict:
    dataset_id = str(payload.get("dataset_id") or "kcl-era5")
    meta = resolve(dataset_id)
    if meta["kind"] != "netcdf":
        raise ValueError("JULES needs a NetCDF forcing file. Use Kings College ERA5, or open Site tools to upload one.")
    info = inspect_forcing(Path(meta["path"]))
    if info["missing_variables"]:
        raise ValueError("forcing is missing " + ", ".join(info["missing_variables"]))
    run_start = str(payload.get("run_start") or "2012-04-01 00:00:00")
    run_end = str(payload.get("run_end") or "2012-04-02 00:00:00")
    if run_start < info["time_start"]:
        run_start = info["time_start"]
    if run_end > info["time_end"]:
        run_end = info["time_end"]
    if run_end <= run_start:
        start = datetime.strptime(run_start, STAMP)
        run_end = (start + timedelta(days=1)).strftime(STAMP)
        if run_end > info["time_end"]:
            run_end = info["time_end"]
    run_id = str(payload.get("run_id") or ("studio-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    started = create_and_start(
        run_id=run_id,
        forcing=Path(meta["path"]),
        data_start=info["time_start"],
        data_end=info["time_end"],
        run_start=run_start,
        run_end=run_end,
        mode=mode,
    )
    deadline = time.time() + 180
    status = started
    while time.time() < deadline:
        status = read_status(run_id)
        if status.get("status") in {"succeeded", "failed"}:
            break
        time.sleep(1)
    if status.get("status") != "succeeded":
        log = tail_log(run_id, 40)
        raise ValueError(status.get("message") or "JULES did not finish") if not log else ValueError(log[-400:])
    charts = read_charts(case_dir(run_id))
    air = next((panel for panel in charts.get("panels") or [] if panel.get("variable") == "t1p5m_gb"), None)
    mean_air = None
    if air and air.get("values"):
        vals = [v for v in air["values"] if v is not None]
        mean_air = round(sum(vals) / len(vals), 2) if vals else None
    place = payload.get("place") or {}
    return {
        "engine": "jules",
        "mode": mode,
        "scale": "point",
        "weather": "archive",
        "start": run_start[:10],
        "end": run_end[:10],
        "run_start": run_start,
        "run_end": run_end,
        "place": {
            "name": place.get("name") or "Kings College London",
            "lat": info.get("latitude") or 51.51,
            "lon": info.get("longitude") or -0.12,
            "country": place.get("country") or "United Kingdom",
        },
        "dataset": {"id": meta["id"], "label": meta["label"]},
        "run": status,
        "charts": charts,
        "stats": {
            "mean_air_c": mean_air,
            "mean_canyon_c": mean_air,
            "mean_rh_pct": None,
            "mean_wind": None,
        },
        "members": [],
        "composite": None,
        "note": "JULES ran the Kings College urban point with ERA5 forcing. Morphology stays on the KCL ancillary; the globe location is for context.",
    }


def _start_jules(payload: dict) -> dict:
    mode = str(payload.get("mode") or "urban_heat")
    if mode not in JULES_MODES:
        raise ValueError(f"unknown JULES mode {mode}")
    dataset_id = str(payload.get("dataset_id") or "kcl-era5")
    meta = resolve(dataset_id)
    if meta["kind"] != "netcdf":
        raise ValueError("JULES needs a NetCDF forcing file; CSV is for the CLMU column")
    info = inspect_forcing(Path(meta["path"]))
    if info["missing_variables"]:
        raise ValueError("forcing is missing " + ", ".join(info["missing_variables"]))
    data_start = info["time_start"]
    data_end = info["time_end"]
    run_start = str(payload.get("run_start") or "2012-04-01 00:00:00")
    window = str(payload.get("window") or "1d")
    if window in {"custom", "brush"}:
        run_end = str(payload["run_end"])
    else:
        if window not in WINDOWS:
            raise ValueError("window must be 1d, 7d, 30d, or custom")
        start = datetime.strptime(run_start, STAMP)
        run_end = (start + timedelta(days=WINDOWS[window])).strftime(STAMP)
    if run_start < data_start or run_end > data_end:
        raise ValueError(f"run window must sit inside {data_start} to {data_end}")
    run_id = str(payload.get("run_id") or ("jules-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    return create_and_start(
        run_id=run_id,
        forcing=Path(meta["path"]),
        data_start=data_start,
        data_end=data_end,
        run_start=run_start,
        run_end=run_end,
        mode=mode,
    )


def _read_json(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0"))
    if length > 8_000_000:
        raise ValueError("request is larger than 8 MB")
    raw = handler.rfile.read(length) if length else b"{}"
    data = json.loads(raw.decode() or "{}")
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


def _read_upload(handler: BaseHTTPRequestHandler) -> tuple[str, bytes, str | None]:
    length = int(handler.headers.get("Content-Length", "0"))
    content_type = handler.headers.get("Content-Type", "")
    raw = handler.rfile.read(length) if length else b""
    if "multipart/form-data" not in content_type:
        raise ValueError("upload the file as multipart/form-data")
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    message = message_from_bytes(header + raw, policy=default)
    filename = None
    content = b""
    dataset_id = None
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if name == "dataset_id":
            dataset_id = (part.get_content() or "").strip() or None
            continue
        if name == "file":
            filename = part.get_filename()
            content = part.get_payload(decode=True) or b""
    if not filename:
        raise ValueError("choose a file to upload")
    return filename, content, dataset_id


def main() -> None:
    if (BUILTIN_RUN_DIR / "output").is_dir():
        register_builtin("kcl_default", BUILTIN_RUN_DIR)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.request_queue_size = 128
    version = version_info()
    host = socket.gethostname()
    print(f"Land-surface studio  {version['tag']}", flush=True)
    print(
        "paths: library={} datasets={} usurf={} cases={} jules={}".format(
            STUDIO_LIBRARY, DATA_DIR, USURF_DIR, CASES_DIR, JULES_EXE
        ),
        flush=True,
    )
    print(f"open http://{host}:{PORT}  or  http://127.0.0.1:{PORT}", flush=True)
    shown = []
    try:
        for item in socket.getaddrinfo(host, None, socket.AF_INET):
            ip = item[4][0]
            if ip not in shown and not ip.startswith("127."):
                shown.append(ip)
        for ip in socket.gethostbyname_ex(host)[2]:
            if ip not in shown and not ip.startswith("127."):
                shown.append(ip)
    except OSError:
        pass
    for ip in shown:
        print(f"open http://{ip}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
