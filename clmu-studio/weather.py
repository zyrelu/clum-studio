"""Hourly meteorological forcing downloads.

Open-Meteo and NASA POWER need no key. Open-Meteo customer URLs, Visual
Crossing, and Copernicus CDS ERA5 refuse to download until an API key is stored.
"""

from __future__ import annotations

import io
import json
import math
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from library import load_forcing, save_forcing
from api_keys import KeyRequired, get_secret, require_key, source_info

ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
CUSTOMER = "https://customer-api.open-meteo.com/v1/archive"
FORECAST = "https://historical-forecast-api.open-meteo.com/v1/forecast"
NASA = "https://power.larc.nasa.gov/api/temporal/hourly/point"
VISUAL = "https://weather.visualcrossing.com/VisualCrossingWebServices/rest/services/timeline"
CDS_API = "https://cds.climate.copernicus.eu/api"
CDS_PROCESS = CDS_API + "/retrieve/v1/processes/reanalysis-era5-single-levels/execute/"
HOURLY = (
    "temperature_2m,relative_humidity_2m,wind_speed_10m,"
    "shortwave_radiation,direct_radiation,diffuse_radiation,precipitation"
)
TIMEOUT = 60
CDS_TIMEOUT = 180
_CACHE: dict[tuple, dict] = {}
OPEN_METEO = {
    "open-meteo": {"host": ARCHIVE, "models": None, "label": "Open-Meteo ERA5 (25 km)"},
    "open-meteo-era5-land": {"host": ARCHIVE, "models": "era5_land", "label": "Open-Meteo ERA5-Land (9 km)"},
    "open-meteo-ifs": {"host": ARCHIVE, "models": "ecmwf_ifs", "label": "Open-Meteo ECMWF IFS"},
    "open-meteo-gfs": {"host": FORECAST, "models": "gfs_seamless", "label": "NOAA GFS historical forecast"},
    "open-meteo-icon": {"host": FORECAST, "models": "icon_seamless", "label": "DWD ICON historical forecast"},
    "open-meteo-best": {"host": FORECAST, "models": "best_match", "label": "Open-Meteo best-match forecast"},
    "open-meteo-key": {"host": CUSTOMER, "models": None, "label": "Open-Meteo ERA5 (API key)"},
}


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
    start_dt = start if hasattr(start, "year") else datetime.strptime(start_s, "%Y-%m-%d")
    end_dt = end if hasattr(end, "year") else datetime.strptime(end_s, "%Y-%m-%d")
    if (end_dt - start_dt).days + 1 > 366:
        return _fetch_by_year(point, start_dt, end_dt, source)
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
    if source in OPEN_METEO:
        rows, provider = _from_open_meteo(lat, lon, start_s, end_s, source)
    elif source == "nasa-power":
        rows, provider = _from_nasa(lat, lon, start_s, end_s, name)
    elif source == "visualcrossing":
        rows, provider = _from_visualcrossing(lat, lon, start_s, end_s, name)
    elif source == "cds-era5":
        rows, provider = _from_cds(lat, lon, start_s, end_s, name)
    else:
        raise ValueError("unknown forcing source " + source)
    rows = [row for row in rows if start_s <= str(row.get("time") or "")[:10] <= end_s]
    if not rows:
        raise ValueError(source_info(source)["label"] + " returned no hours inside " + start_s + " to " + end_s + ".")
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


def _fetch_by_year(point: dict, start: datetime, end: datetime, source: str) -> dict:
    """Split multi-year archive requests so each HTTP call stays near one year."""
    parts = []
    cached = True
    cursor = start
    while cursor <= end:
        year_end = min(datetime(cursor.year, 12, 31), end)
        parts.append(fetch_one(point, cursor, year_end, source))
        cached = cached and bool(parts[-1].get("cached"))
        cursor = year_end + timedelta(days=1)
    rows = []
    for part in parts:
        rows.extend(part.get("rows") or [])
    if not rows:
        raise ValueError(source_info(source)["label"] + " returned no hours inside " + start.strftime("%Y-%m-%d") + " to " + end.strftime("%Y-%m-%d") + ".")
    name = str(point.get("name") or "point")
    lat = float(point["lat"])
    lon = float(point["lon"])
    provider = parts[0].get("provider") or source_info(source)["label"]
    stored = save_forcing(
        lat, lon, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"),
        rows, provider, name=name, source=source,
    )
    packed = {"provider": provider, "rows": rows, "path": stored["path"], "cached": cached}
    _CACHE[(source, round(lat, 4), round(lon, 4), start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))] = packed
    return {
        "name": name,
        "lat": lat,
        "lon": lon,
        "rows": rows,
        "provider": provider,
        "path": packed["path"],
        "cached": cached,
        "source": source,
    }


def fetch_open_meteo(point: dict, start: datetime, end: datetime) -> dict:
    return fetch_one(point, start, end, "open-meteo")


def _from_open_meteo(lat: float, lon: float, start: str, end: str, source: str) -> tuple[list[dict], str]:
    spec = OPEN_METEO[source]
    key = get_secret("openmeteo") if source == "open-meteo-key" else ""
    host = spec["host"]
    if source == "open-meteo-key":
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
    if spec.get("models"):
        query["models"] = spec["models"]
    if key:
        query["apikey"] = key
    payload = _http_json(host + "?" + urlencode(query), spec["label"], source)
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    tair = hourly.get("temperature_2m") or []
    rows = []
    for index, stamp in enumerate(times):
        if index >= len(tair) or tair[index] is None:
            continue
        rh = _at(hourly.get("relative_humidity_2m"), index, 55.0)
        wind = _at(hourly.get("wind_speed_10m"), index, 2.5)
        sw = max(0.0, float(_at(hourly.get("shortwave_radiation"), index, 0.0)))
        sw_dir = _at(hourly.get("direct_radiation"), index, None)
        sw_dif = _at(hourly.get("diffuse_radiation"), index, None)
        if sw_dir is None:
            sw_dir = 0.8 * sw
            sw_dif = 0.2 * sw
        rows.append({
            "time": stamp,
            "tair_c": float(tair[index]),
            "rh": float(rh) / 100.0 if rh > 1.0 else float(rh),
            "wind": float(wind),
            "sw_down": sw,
            "sw_dir": max(0.0, float(sw_dir)),
            "sw_dif": max(0.0, float(sw_dif or 0.0)),
            "precip_mm": max(0.0, float(_at(hourly.get("precipitation"), index, 0.0))),
        })
    if not rows:
        raise ValueError(
            spec["label"] + " has no temperatures for this period. "
            "Reanalyses usually lag a few days; forecast archives stop at the last available cycle."
        )
    return rows, spec["label"]


def _from_nasa(lat: float, lon: float, start: str, end: str, name: str) -> tuple[list[dict], str]:
    query = {
        "parameters": "T2M,RH2M,WS10M,ALLSKY_SFC_SW_DWN,ALLSKY_SFC_LW_DWN,PRECTOTCORR",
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
        lw = float(props.get("ALLSKY_SFC_LW_DWN", {}).get(stamp) or 0.0)
        if sw >= 1e20:
            sw = 0.0
        if rain >= 1e20:
            rain = 0.0
        if lw >= 1e20:
            lw = None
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
            "lw_down": None if lw is None else max(0.0, lw),
        })
    if not rows:
        raise ValueError("NASA POWER has no usable hourly rows for " + name + ".")
    return rows, "NASA POWER hourly point"


def _from_visualcrossing(lat: float, lon: float, start: str, end: str, name: str) -> tuple[list[dict], str]:
    key = require_key("visualcrossing")
    path = f"{lat:.4f},{lon:.4f}/{start}/{end}"
    query = {
        "unitGroup": "metric",
        "include": "hours",
        "contentType": "json",
        "key": key,
    }
    url = f"{VISUAL}/{path}?{urlencode(query)}"
    payload = _http_json(url, "Visual Crossing", "visualcrossing")
    rows = rows_from_visualcrossing(payload)
    if not rows:
        raise ValueError("Visual Crossing has no hourly temperatures for " + name + ".")
    return rows, "Visual Crossing Timeline hourly"


def rows_from_visualcrossing(payload: dict) -> list[dict]:
    rows = []
    for day in payload.get("days") or []:
        for hour in day.get("hours") or []:
            temp = hour.get("temp")
            if temp is None:
                continue
            rh = float(hour.get("humidity") or 55.0)
            wind_kmh = float(hour.get("windspeed") or 9.0)
            sw = max(0.0, float(hour.get("solarradiation") or 0.0))
            rain = max(0.0, float(hour.get("precip") or 0.0))
            stamp = str(hour.get("datetime") or "")
            if "T" not in stamp:
                stamp = str(day.get("datetime") or "") + "T" + stamp[:5]
            rows.append({
                "time": stamp[:16],
                "tair_c": float(temp),
                "rh": rh / 100.0 if rh > 1.0 else rh,
                "wind": wind_kmh / 3.6,
                "sw_down": sw,
                "sw_dir": 0.8 * sw,
                "sw_dif": 0.2 * sw,
                "precip_mm": rain,
            })
    return rows


def _from_cds(lat: float, lon: float, start: str, end: str, name: str) -> tuple[list[dict], str]:
    key = require_key("cds-era5")
    raw = _cds_retrieve_bytes(lat, lon, start, end, key)
    rows = rows_from_era5_netcdf(raw, lat, lon)
    if not rows:
        raise ValueError("Copernicus CDS ERA5 has no hourly temperatures for " + name + ".")
    return rows, "Copernicus CDS ERA5 hourly"


def _cds_retrieve_bytes(lat: float, lon: float, start: str, end: str, key: str) -> bytes:
    begin = datetime.strptime(start, "%Y-%m-%d")
    finish = datetime.strptime(end, "%Y-%m-%d")
    years, months, days = set(), set(), set()
    cursor = begin
    while cursor <= finish:
        years.add(f"{cursor.year:04d}")
        months.add(f"{cursor.month:02d}")
        days.add(f"{cursor.day:02d}")
        cursor += timedelta(days=1)
    pad = 0.25
    request = {
        "inputs": {
            "product_type": ["reanalysis"],
            "variable": [
                "2m_temperature",
                "2m_dewpoint_temperature",
                "10m_u_component_of_wind",
                "10m_v_component_of_wind",
                "surface_solar_radiation_downwards",
                "total_precipitation",
            ],
            "year": sorted(years),
            "month": sorted(months),
            "day": sorted(days),
            "time": [f"{hour:02d}:00" for hour in range(24)],
            "area": [lat + pad, lon - pad, lat - pad, lon + pad],
            "data_format": "netcdf",
            "download_format": "unarchived",
        }
    }
    headers = {
        "PRIVATE-TOKEN": key,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Prefer": "respond-async",
        "User-Agent": "clmu-studio/1.0 (urban land-surface research)",
    }
    payload, extra = _http_json_ex(
        CDS_PROCESS,
        "Copernicus CDS",
        "cds-era5",
        data=json.dumps(request).encode(),
        headers=headers,
        timeout=TIMEOUT,
    )
    job_id = (
        (payload or {}).get("jobID")
        or (payload or {}).get("job_id")
        or (payload or {}).get("id")
        or _job_from_location(extra.get("location") or "")
    )
    if not job_id:
        raise ValueError("Copernicus CDS did not return a retrieve job id.")
    deadline = time.time() + CDS_TIMEOUT
    job_url = f"{CDS_API}/retrieve/v1/jobs/{job_id}"
    while time.time() < deadline:
        status_body, _ = _http_json_ex(job_url, "Copernicus CDS", "cds-era5", headers=headers, timeout=TIMEOUT)
        status = str((status_body or {}).get("status") or "").lower()
        if status in {"successful", "completed"}:
            href = _cds_result_href(status_body, job_id)
            return _http_bytes(href, "Copernicus CDS", "cds-era5", headers=headers, timeout=CDS_TIMEOUT)
        if status in {"failed", "dismissed", "rejected"}:
            message = (status_body or {}).get("message") or status
            raise ValueError("Copernicus CDS job " + status + ": " + str(message))
        time.sleep(2)
    raise ValueError("Copernicus CDS retrieve timed out. The queue may be busy; try again in a minute.")


def _job_from_location(location: str) -> str:
    if "/jobs/" not in location:
        return ""
    return location.rstrip("/").split("/jobs/")[-1].split("/")[0]


def _cds_result_href(payload: dict, job_id: str) -> str:
    asset = ((payload.get("asset") or {}).get("value") or {})
    if asset.get("href"):
        return str(asset["href"])
    for link in payload.get("links") or []:
        if str(link.get("rel") or "") in {"asset", "results", "result"} and link.get("href"):
            return str(link["href"])
    results, _ = _http_json_ex(
        f"{CDS_API}/retrieve/v1/jobs/{job_id}/results/",
        "Copernicus CDS",
        "cds-era5",
        headers={"PRIVATE-TOKEN": get_secret("cds"), "Accept": "application/json"},
        timeout=TIMEOUT,
    )
    href = ((results.get("asset") or {}).get("value") or {}).get("href")
    if href:
        return str(href)
    raise ValueError("Copernicus CDS job finished but no download URL was returned.")


def rows_from_era5_netcdf(raw: bytes, lat: float, lon: float) -> list[dict]:
    import numpy as np
    import xarray as xr

    data = raw
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = [name for name in archive.namelist() if name.endswith(".nc")]
            if not names:
                raise ValueError("Copernicus CDS zip had no NetCDF file.")
            data = archive.read(names[0])
    dataset = xr.open_dataset(io.BytesIO(data), engine="netcdf4", decode_timedelta=True)
    try:
        lat_name = "latitude" if "latitude" in dataset.coords else "lat"
        lon_name = "longitude" if "longitude" in dataset.coords else "lon"
        point = dataset.sel({lat_name: lat, lon_name: lon}, method="nearest")
        time_name = "valid_time" if "valid_time" in point.coords else "time"
        times = point[time_name].values
        tair = _cds_var(point, ("t2m", "2m_temperature"))
        dew = _cds_var(point, ("d2m", "2m_dewpoint_temperature"))
        u10 = _cds_var(point, ("u10", "10m_u_component_of_wind"))
        v10 = _cds_var(point, ("v10", "10m_v_component_of_wind"))
        ssrd = _cds_var(point, ("ssrd", "surface_solar_radiation_downwards"))
        rain = _cds_var(point, ("tp", "total_precipitation"))
        rows = []
        for index, stamp in enumerate(times):
            temp = tair[index] if tair is not None and index < len(tair) else None
            if temp is None or (isinstance(temp, float) and math.isnan(temp)):
                continue
            t_c = float(temp) - 273.15 if float(temp) > 100 else float(temp)
            td = dew[index] if dew is not None and index < len(dew) else t_c
            td_c = float(td) - 273.15 if float(td) > 100 else float(td)
            uu = float(u10[index]) if u10 is not None and index < len(u10) else 0.0
            vv = float(v10[index]) if v10 is not None and index < len(v10) else 0.0
            sw = float(ssrd[index]) if ssrd is not None and index < len(ssrd) else 0.0
            if sw > 2000:
                sw = sw / 3600.0
            precip = float(rain[index]) if rain is not None and index < len(rain) else 0.0
            if precip < 0.2:
                precip = precip * 1000.0
            iso = np.datetime_as_string(np.datetime64(stamp), unit="m")
            rows.append({
                "time": iso.replace(" ", "T")[:16],
                "tair_c": t_c,
                "rh": _rh_from_dewpoint(t_c, td_c),
                "wind": math.hypot(uu, vv),
                "sw_down": max(0.0, sw),
                "sw_dir": max(0.0, 0.8 * sw),
                "sw_dif": max(0.0, 0.2 * sw),
                "precip_mm": max(0.0, precip),
            })
        return rows
    finally:
        dataset.close()


def _cds_var(point, names: tuple[str, ...]):
    for name in names:
        if name in point:
            values = point[name].values
            return values.reshape(-1)
    return None


def _rh_from_dewpoint(t_c: float, td_c: float) -> float:
    es = 6.112 * math.exp(17.67 * t_c / (t_c + 243.5))
    e = 6.112 * math.exp(17.67 * td_c / (td_c + 243.5))
    if es <= 0:
        return 0.55
    return max(0.05, min(1.0, e / es))


def _nasa_stamp(stamp: str) -> str:
    text = str(stamp)
    if len(text) >= 10:
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}T{text[8:10]}:00"
    return text


def _http_json(url: str, label: str, source: str = "open-meteo") -> dict[str, Any]:
    payload, _ = _http_json_ex(url, label, source)
    return payload


def _http_json_ex(
    url: str,
    label: str,
    source: str,
    data: bytes | None = None,
    headers: dict | None = None,
    timeout: int = TIMEOUT,
) -> tuple[dict[str, Any], dict]:
    raw, extra = _http_bytes_ex(url, label, source, data=data, headers=headers, timeout=timeout)
    if not raw:
        return {}, extra
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(label + " returned invalid JSON.") from error
    if isinstance(payload, dict) and payload.get("error"):
        raise ValueError(str(payload.get("reason") or payload.get("messages") or (label + " error.")))
    if not isinstance(payload, dict):
        raise ValueError(label + " returned an unexpected payload.")
    return payload, extra


def _http_bytes(url: str, label: str, source: str, headers: dict | None = None, timeout: int = TIMEOUT) -> bytes:
    raw, _ = _http_bytes_ex(url, label, source, headers=headers, timeout=timeout)
    return raw


def _http_bytes_ex(
    url: str,
    label: str,
    source: str,
    data: bytes | None = None,
    headers: dict | None = None,
    timeout: int = TIMEOUT,
) -> tuple[bytes, dict]:
    request_headers = {"User-Agent": "clmu-studio/1.0 (urban land-surface research)"}
    if headers:
        request_headers.update(headers)
    request = Request(url, data=data, headers=request_headers, method="POST" if data is not None else "GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            extra = {"location": response.headers.get("Location") or response.geturl()}
            return response.read(), extra
    except HTTPError as error:
        if error.code in {401, 403}:
            raise KeyRequired(
                source,
                label + " refused the request (HTTP " + str(error.code) + "). Paste a valid API key.",
            ) from error
        if error.code == 429:
            if source in {"open-meteo", "open-meteo-key"}:
                raise KeyRequired(source, label + " rate-limited the download. Save a customer API key and retry.") from error
            raise ValueError(label + " rate-limited the download. Wait and retry.") from error
        detail = ""
        try:
            detail = error.read().decode("utf-8", "ignore")[:240]
        except Exception:
            pass
        raise ValueError(label + " HTTP " + str(error.code) + (": " + detail if detail else ".")) from error
    except URLError as error:
        raise ValueError("Could not reach " + label + " from this server: " + str(error.reason)) from error
    except TimeoutError as error:
        raise ValueError(label + " timed out.") from error


def _at(values, index: int, default: float) -> float:
    if not values or index >= len(values) or values[index] is None:
        return default
    return float(values[index])
