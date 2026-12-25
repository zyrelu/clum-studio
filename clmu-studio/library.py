"""On-disk library for downloaded forcing and sampled U-Surf parameters.

Layout (under STUDIO_LIBRARY_DIR, default clmu-studio/library):

  forcing/era5/{latlon}/{start}_{end}.json
  forcing/era5/{latlon}/{start}_{end}.csv
  surface/usurf/{latlon}.json
  index.json

Coordinates are rounded to 0.0001° so a re-run of the same city reuses the file
instead of writing another globe-*.csv into datasets/.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIBRARY = Path(os.environ.get("STUDIO_LIBRARY_DIR") or (ROOT / "library"))
FORCING_ROOT = LIBRARY / "forcing"
FORCING = FORCING_ROOT / "era5"
SURFACE = LIBRARY / "surface" / "usurf"
INDEX = LIBRARY / "index.json"
_SOURCE_DIR = {
    "open-meteo": "era5",
    "era5": "era5",
    "open-meteo-era5-land": "era5-land",
    "open-meteo-ifs": "ecmwf-ifs",
    "open-meteo-gfs": "gfs",
    "open-meteo-icon": "icon",
    "open-meteo-best": "best-match",
    "open-meteo-key": "openmeteo-key",
    "nasa-power": "nasa-power",
    "cds-era5": "cds-era5",
    "visualcrossing": "visualcrossing",
}


def coord_key(lat: float, lon: float) -> str:
    lat = round(float(lat), 4)
    lon = round(float(lon), 4)
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.4f}{ns}_{abs(lon):.4f}{ew}".replace(".", "p")


def forcing_paths(lat: float, lon: float, start: str, end: str, source: str = "open-meteo") -> tuple[Path, Path]:
    folder = FORCING_ROOT / _SOURCE_DIR.get(source, source) / coord_key(lat, lon)
    stem = f"{start}_{end}"
    return folder / f"{stem}.json", folder / f"{stem}.csv"


def load_forcing(lat: float, lon: float, start: str, end: str, source: str = "open-meteo") -> dict | None:
    path, _ = forcing_paths(lat, lon, start, end, source)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text())
    if not payload.get("rows"):
        return None
    payload["cached"] = True
    payload["path"] = str(path)
    return payload


def save_forcing(
    lat: float,
    lon: float,
    start: str,
    end: str,
    rows: list[dict],
    provider: str,
    name: str = "",
    source: str = "open-meteo",
) -> dict:
    json_path, csv_path = forcing_paths(lat, lon, start, end, source)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "kind": "forcing",
        "source": source,
        "provider": provider,
        "name": name,
        "lat": round(float(lat), 4),
        "lon": round(float(lon), 4),
        "start": start,
        "end": end,
        "n_hours": len(rows),
        "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "path": str(json_path),
        "csv": str(csv_path),
        "rows": rows,
    }
    json_path.write_text(json.dumps(payload))
    fields = ["time", "tair_c", "rh", "wind", "sw_down", "sw_dir", "sw_dif", "precip_mm"]
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fields})
    _refresh_index()
    public = dict(payload)
    public.pop("rows", None)
    public["bytes"] = json_path.stat().st_size + csv_path.stat().st_size
    public["cached"] = False
    return public


def load_surface(lat: float, lon: float) -> dict | None:
    path = SURFACE / f"{coord_key(lat, lon)}.json"
    if not path.is_file():
        return None
    payload = json.loads(path.read_text())
    payload["cached"] = True
    payload["path"] = str(path)
    return payload


def save_surface(lat: float, lon: float, params: dict) -> dict:
    SURFACE.mkdir(parents=True, exist_ok=True)
    path = SURFACE / f"{coord_key(lat, lon)}.json"
    payload = dict(params)
    payload["record"] = "surface"
    payload["lat_query"] = round(float(lat), 4)
    payload["lon_query"] = round(float(lon), 4)
    payload["fetched"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload["path"] = str(path)
    path.write_text(json.dumps(payload, indent=2))
    _refresh_index()
    payload["cached"] = False
    return payload


def list_library() -> dict:
    if INDEX.is_file():
        try:
            return json.loads(INDEX.read_text())
        except json.JSONDecodeError:
            pass
    return _refresh_index()


def _refresh_index() -> dict:
    forcing = []
    for path in sorted(FORCING_ROOT.glob("*/*/*.json")):
        try:
            item = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        forcing.append({
            "name": item.get("name"),
            "lat": item.get("lat"),
            "lon": item.get("lon"),
            "start": item.get("start"),
            "end": item.get("end"),
            "n_hours": item.get("n_hours"),
            "provider": item.get("provider"),
            "path": str(path),
            "csv": item.get("csv"),
            "bytes": path.stat().st_size,
            "fetched": item.get("fetched"),
        })
    surface = []
    for path in sorted(SURFACE.glob("*.json")):
        try:
            item = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        surface.append({
            "label": item.get("label"),
            "lat": item.get("lat_query") or item.get("lat"),
            "lon": item.get("lon_query") or item.get("lon"),
            "ht_roof": item.get("ht_roof"),
            "canyon_hwr": item.get("canyon_hwr"),
            "path": str(path),
            "fetched": item.get("fetched"),
        })
    body = {
        "root": str(LIBRARY),
        "forcing": forcing,
        "surface": surface,
    }
    LIBRARY.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(body, indent=2))
    return body
