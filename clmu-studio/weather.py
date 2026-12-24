"""Hourly meteorological forcing downloads.

Open-Meteo and NASA POWER need no key. Open-Meteo customer URLs and Copernicus
CDS ERA5 refuse to download until an API key is stored.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from library import load_forcing, save_forcing
from api_keys import KeyRequired, get_secret, require_key, source_info

ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
CUSTOMER = "https://customer-api.open-meteo.com/v1/archive"
NASA = "https://power.larc.nasa.gov/api/temporal/hourly/point"
HOURLY = (
    "temperature_2m,relative_humidity_2m,wind_speed_10m,"
    "shortwave_radiation,direct_radiation,diffuse_radiation,precipitation"
)
TIMEOUT = 60
_CACHE: dict[tuple, dict] = {}


def fetch_many(points: list[dict], start: datetime, end: datetime, source: str = "open-meteo") -> list[dict]:
    if not points:
        raise ValueError("no places to download weather for")
    source_info(source)
    require_key(source)
    with ThreadPoolExecutor(max_workers=min(4, len(points))) as pool:
        return list(pool.map(lambda point: fetch_one(point, start, end, source), points))


def fetch_one(point: dict, start: datetime, end: datetime, source: str = "open-meteo") -> dict:
    lat = float(point["lat"])
    lon = float(point["lon"])
    name = str(point.get("name") or "point")
    start_s = start.strftime("%Y-%m-%d") if hasattr(start, "strftime") else str(start)[:10]
    end_s = end.strftime("%Y-%m-%d") if hasattr(end, "strftime") else str(end)[:10]
    cache_key = (source, round(lat, 4), round(lon, 4), start_s, end_s)
    cached = _CACHE.get(cache_key)
    if cached is None:
        disk = load_forcing(lat, lon, start_s, end_s, source)
        if disk:
            cached = {
                "provider": disk.get("provider") or source_info(source)["label"],
                "rows": disk["rows"],
                "path": disk.get("path"),
                "cached": True,
            }
            _CACHE[cache_key] = cached
    if cached is not None:
        return {
            "name": name,
            "lat": lat,
            "lon": lon,
            "rows": cached["rows"],
            "provider": cached["provider"],
            "path": cached.get("path"),
            "cached": bool(cached.get("cached")),
            "source": source,
        }
    if source == "cds-era5":
        require_key(source)
        raise ValueError(
            "Copernicus CDS ERA5 key is saved, but the CDS retrieve job is not wired for this studio yet. "
            "Use Open-Meteo ERA5 or NASA POWER for hourly point forcing."
        )
    if source in {"open-meteo", "open-meteo-key"}:
        rows, provider = _from_open_meteo(lat, lon, start_s, end_s, source)
    elif source == "nasa-power":
        rows, provider = _from_nasa(lat, lon, start_s, end_s, name)
    else:
        raise ValueError("unknown forcing source " + source)
    stored = save_forcing(lat, lon, start_s, end_s, rows, provider, name=name, source=source)
    packed = {"provider": provider, "rows": rows, "path": stored["path"], "cached": True}
    _CACHE[cache_key] = packed
    return {
        "name": name,
        "lat": lat,
        "lon": lon,
        "rows": rows,
        "provider": provider,
        "path": packed["path"],
        "cached": False,
        "source": source,
    }


def fetch_open_meteo(point: dict, start: datetime, end: datetime) -> dict:
    return fetch_one(point, start, end, "open-meteo")


def _from_open_meteo(lat: float, lon: float, start: str, end: str, source: str) -> tuple[list[dict], str]:
    key = get_secret("openmeteo") if source == "open-meteo-key" else ""
    host = CUSTOMER if key else ARCHIVE
    query = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "start_date": start,
        "end_date": end,
        "hourly": HOURLY,
        "wind_speed_unit": "ms",
        "timezone": "UTC",
    }
    if key:
        query["apikey"] = key
    payload = _http_json(host + "?" + urlencode(query), "Open-Meteo", source)
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    tair = hourly.get("temperature_2m") or []
    rows = []
    for index, stamp in enumerate(times):
        if index >= len(tair) or tair[index] is None:
            continue
        rh = _at(hourly.get("relative_humidity_2m"), index, 55.0)
        wind = _at(hourly.get("wind_speed_10m"), index, 2.5)
        rows.append({
            "time": stamp,
            "tair_c": float(tair[index]),
            "rh": float(rh) / 100.0 if rh > 1.0 else float(rh),
            "wind": float(wind),
            "sw_down": max(0.0, float(_at(hourly.get("shortwave_radiation"), index, 0.0))),
            "sw_dir": max(0.0, float(_at(hourly.get("direct_radiation"), index, 0.0))),
            "sw_dif": max(0.0, float(_at(hourly.get("diffuse_radiation"), index, 0.0))),
            "precip_mm": max(0.0, float(_at(hourly.get("precipitation"), index, 0.0))),
        })
    if not rows:
        raise ValueError(
            "Open-Meteo ERA5 has no temperatures for this period. "
            "ERA5 usually lags about five days."
        )
    label = "Open-Meteo ERA5 hourly archive" + (" (API key)" if key else "")
    return rows, label


def _from_nasa(lat: float, lon: float, start: str, end: str, name: str) -> tuple[list[dict], str]:
    query = {
        "parameters": "T2M,RH2M,WS10M,ALLSKY_SFC_SW_DWN,PRECTOTCORR",
        "community": "RE",
        "longitude": f"{lon:.4f}",
        "latitude": f"{lat:.4f}",
        "start": start.replace("-", ""),
        "end": end.replace("-", ""),
        "format": "JSON",
        "time-standard": "utc",
    }
    payload = _http_json(NASA + "?" + urlencode(query), "NASA POWER", "nasa-power")
    props = (payload.get("properties") or {}).get("parameter") or {}
    tair = props.get("T2M") or {}
    if not tair:
        raise ValueError("NASA POWER returned no temperatures for " + name + ".")
    rows = []
    for stamp, temp in sorted(tair.items()):
        if temp is None or float(temp) >= 1e20:
            continue
        rh = float(props.get("RH2M", {}).get(stamp) or 55.0)
        wind = float(props.get("WS10M", {}).get(stamp) or 2.5)
        sw = float(props.get("ALLSKY_SFC_SW_DWN", {}).get(stamp) or 0.0)
        rain = float(props.get("PRECTOTCORR", {}).get(stamp) or 0.0)
        if sw >= 1e20:
            sw = 0.0
        if rain >= 1e20:
            rain = 0.0
        iso = _nasa_stamp(stamp)
        rows.append({
            "time": iso,
            "tair_c": float(temp),
            "rh": rh / 100.0 if rh > 1.0 else rh,
            "wind": wind,
            "sw_down": max(0.0, sw),
            "sw_dir": max(0.0, 0.8 * sw),
            "sw_dif": max(0.0, 0.2 * sw),
            "precip_mm": max(0.0, rain),
        })
    if not rows:
        raise ValueError("NASA POWER has no usable hourly rows for " + name + ".")
    return rows, "NASA POWER hourly point"


def _nasa_stamp(stamp: str) -> str:
    text = str(stamp)
    if len(text) >= 10:
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}T{text[8:10]}:00"
    return text


def _http_json(url: str, label: str, source: str = "open-meteo") -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": "clmu-studio/1.0 (urban land-surface research)"})
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read()
    except HTTPError as error:
        if error.code in {401, 403}:
            raise KeyRequired(
                source,
                label + " refused the request (HTTP " + str(error.code) + "). Check the API key.",
            ) from error
        raise ValueError(label + " HTTP " + str(error.code) + ".") from error
    except URLError as error:
        raise ValueError("Could not reach " + label + " from this server: " + str(error.reason)) from error
    except TimeoutError as error:
        raise ValueError(label + " timed out.") from error
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(label + " returned invalid JSON.") from error
    if payload.get("error"):
        raise ValueError(str(payload.get("reason") or payload.get("messages") or (label + " error.")))
    return payload


def _at(values, index: int, default: float) -> float:
    if not values or index >= len(values) or values[index] is None:
        return default
    return float(values[index])
