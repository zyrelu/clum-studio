"""API keys for forcing downloads. Keys are never returned to the browser."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SECRETS_PATH = ROOT / "library" / "secrets.json"

ENV_MAP = {
    "openmeteo": "OPENMETEO_API_KEY",
    "cds": "CDSAPI_KEY",
    "visualcrossing": "VISUALCROSSING_API_KEY",
}

SOURCES = [
    {
        "id": "open-meteo",
        "label": "ERA5",
        "group": "reanalysis",
        "needs_key": False,
        "key_name": None,
        "hint": "Open-Meteo ERA5 25 km reanalysis. No key.",
    },
    {
        "id": "open-meteo-era5-land",
        "label": "ERA5-Land",
        "group": "reanalysis",
        "needs_key": False,
        "key_name": None,
        "hint": "Open-Meteo ERA5-Land 9 km. Better for urban land surface. No key.",
        "signup": "https://open-meteo.com/en/docs/historical-weather-api",
    },
    {
        "id": "open-meteo-ifs",
        "label": "ECMWF IFS",
        "group": "reanalysis",
        "needs_key": False,
        "key_name": None,
        "hint": "Open-Meteo ECMWF IFS operational analysis. No key.",
        "signup": "https://open-meteo.com/en/docs/historical-weather-api",
    },
    {
        "id": "nasa-power",
        "label": "NASA POWER",
        "group": "reanalysis",
        "needs_key": False,
        "key_name": None,
        "hint": "NASA POWER hourly point, including longwave. No key.",
        "signup": "https://power.larc.nasa.gov/",
    },
    {
        "id": "open-meteo-best",
        "label": "Best match",
        "group": "forecast",
        "needs_key": False,
        "key_name": None,
        "hint": "Open-Meteo historical forecast, local best model. No key.",
        "signup": "https://open-meteo.com/en/docs/historical-forecast-api",
    },
    {
        "id": "open-meteo-gfs",
        "label": "NOAA GFS",
        "group": "forecast",
        "needs_key": False,
        "key_name": None,
        "hint": "NOAA GFS seamless historical forecast via Open-Meteo. No key.",
        "signup": "https://open-meteo.com/en/docs/historical-forecast-api",
    },
    {
        "id": "open-meteo-icon",
        "label": "DWD ICON",
        "group": "forecast",
        "needs_key": False,
        "key_name": None,
        "hint": "DWD ICON seamless historical forecast via Open-Meteo. No key.",
        "signup": "https://open-meteo.com/en/docs/historical-forecast-api",
    },
    {
        "id": "open-meteo-key",
        "label": "Open-Meteo key",
        "group": "keyed",
        "needs_key": True,
        "key_name": "openmeteo",
        "hint": "Customer key from open-meteo.com, used as apikey= on the archive URL.",
        "signup": "https://open-meteo.com/",
    },
    {
        "id": "visualcrossing",
        "label": "Visual Crossing",
        "group": "keyed",
        "needs_key": True,
        "key_name": "visualcrossing",
        "hint": "Timeline API key from visualcrossing.com. Hourly metric weather for a point.",
        "signup": "https://www.visualcrossing.com/weather-api",
    },
    {
        "id": "cds-era5",
        "label": "CDS ERA5",
        "group": "keyed",
        "needs_key": True,
        "key_name": "cds",
        "hint": "Copernicus CDS Personal Access Token. Accept the ERA5 licence first. Queue can take a few minutes.",
        "signup": "https://cds.climate.copernicus.eu/how-to-api",
    },
]


class KeyRequired(ValueError):
    def __init__(self, source: str, message: str):
        super().__init__(message)
        self.source = source
        self.needs_key = True


def source_info(source_id: str) -> dict:
    for item in SOURCES:
        if item["id"] == source_id:
            return item
    raise ValueError("unknown forcing source " + source_id)


def list_sources() -> list[dict]:
    rows = []
    for item in SOURCES:
        row = {key: item[key] for key in ("id", "label", "needs_key", "hint", "signup", "group") if key in item}
        row["has_key"] = bool(item["key_name"] and get_secret(item["key_name"]))
        rows.append(row)
    return rows


def get_secret(name: str) -> str:
    env = ENV_MAP.get(name)
    if env and os.environ.get(env):
        return os.environ[env].strip()
    payload = _load()
    value = str(payload.get(name) or "").strip()
    return value


def save_secret(name: str, value: str) -> dict:
    if name not in ENV_MAP:
        raise ValueError("unknown key name")
    text = str(value or "").strip()
    if not text:
        raise ValueError("API key is empty")
    payload = _load()
    payload[name] = text
    SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRETS_PATH.write_text(json.dumps(payload, indent=2))
    try:
        os.chmod(SECRETS_PATH, 0o600)
    except OSError:
        pass
    return {"saved": True, "name": name, "has_key": True}


def require_key(source_id: str) -> str:
    info = source_info(source_id)
    if not info["needs_key"]:
        return ""
    key = get_secret(str(info["key_name"]))
    if key:
        return key
    raise KeyRequired(
        source_id,
        info["label"] + " needs an API key before download. " + info["hint"],
    )


def _load() -> dict:
    if not SECRETS_PATH.is_file():
        return {}
    try:
        payload = json.loads(SECRETS_PATH.read_text())
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}
