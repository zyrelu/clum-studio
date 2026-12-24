"""Point, district, city, and country runs of the CLMU column."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from clmu_column import PRESETS, initial_state, normalize, solar_hour, step_hour
from library import save_forcing
from places import by_id, locate
from usurf import lookup as lookup_usurf
from weather import fetch_many

HOUR_KEYS = (
    "t_air_c",
    "t_canyon_c",
    "t_rural_c",
    "t_roof_c",
    "t_building_c",
    "uhi_canyon_c",
    "qh",
    "qe",
    "sw_down",
    "rh_pct",
    "wind",
    "precip_mm",
)

SCALES = {
    "point": "One urban column at the selected coordinates, using U-Surf 1 km.",
    "district": "One U-Surf 1 km cell at this place, driven by one weather series.",
    "city": "One U-Surf 1 km cell for the city centre.",
    "country": "Sample cities across the country. Each city uses its own weather and U-Surf cell.",
}
WEIGHTS = {"MD": 0.50, "HD": 0.35, "TBD": 0.15}
_STAMP = "%Y-%m-%d"
_MAX_DAYS = 31
_ID = re.compile(r"[^A-Za-z0-9]+")


def run_globe(payload: dict) -> dict:
    scale = str(payload.get("scale") or "point")
    if scale not in SCALES:
        raise ValueError("scale must be point, district, city, or country")
    preset, surface_mode = _surface_choice(payload, scale)
    start, end = _span(payload.get("start"), payload.get("end"))
    points = _points(payload.get("place") or {}, scale, preset)
    supplied = _index_series(payload.get("series"))
    want = str(payload.get("weather") or "").lower()
    forcing_id = str(payload.get("forcing") or payload.get("source") or "open-meteo")
    if forcing_id in {"archive", "era5"}:
        forcing_id = "open-meteo"
    provider = None
    stored = None
    if want in {"archive", "open-meteo", "era5", "nasa-power", "nasa", "open-meteo-key", "cds-era5", "cds"} and not supplied:
        if want in {"nasa-power", "nasa"}:
            forcing_id = "nasa-power"
        elif want in {"open-meteo-key", "cds-era5"}:
            forcing_id = want
        elif want == "cds":
            forcing_id = "cds-era5"
        downloaded = fetch_many(points, start, end, forcing_id)
        provider = downloaded[0].get("provider")
        stored = downloaded[0]
        supplied = _index_series(downloaded)
    weather = "archive" if supplied else "clear-sky"
    members = []
    saved = None
    for index, point in enumerate(points):
        rows, source = _rows_for(point, supplied, start, end)
        overlay = _maybe_usurf(point)
        if overlay is None:
            raise ValueError("U-Surf has no urban cell near " + point["name"] + ".")
        if index == 0:
            saved = _store(point, start, rows, source, stored)
        members.append(_member(point, rows, point["preset"], source, overlay=overlay))
    composite = None
    headline = composite["stats"] if composite else _mean_stats([item["stats"] for item in members])
    return {
        "engine": "clmu",
        "scale": scale,
        "scale_note": SCALES[scale],
        "weather": weather,
        "weather_provider": provider or ("Open-Meteo ERA5 hourly archive" if weather == "archive" else "Clear-sky diagnostic forcing"),
        "forcing": forcing_id if weather == "archive" else "clear-sky",
        "surface_mode": "usurf",
        "library": saved,
        "start": start.strftime(_STAMP),
        "end": end.strftime(_STAMP),
        "place": {
            "name": points[0]["name"] if scale != "country" else (payload.get("place") or {}).get("country") or points[0]["name"],
            "lat": points[0]["lat"],
            "lon": points[0]["lon"],
            "country": (payload.get("place") or {}).get("country"),
        },
        "points": [{"name": item["name"], "lat": item["lat"], "lon": item["lon"]} for item in points],
        "dataset": saved,
        "stats": headline,
        "members": members,
        "composite": composite,
        "surface": members[0]["surface"] if members else None,
        "local_surface": members[0]["surface"] if members else None,
        "checks": _checks(members, weather, "usurf"),
        "note": _note(scale, weather, "usurf"),
    }


def _surface_choice(payload: dict, scale: str) -> tuple[str, str]:
    del payload, scale
    return "HD", "usurf"


def _maybe_usurf(point: dict) -> dict | None:
    try:
        return lookup_usurf(point["lat"], point["lon"], point["name"])
    except (FileNotFoundError, ValueError, OSError):
        return None


def _span(start_text, end_text) -> tuple[datetime, datetime]:
    try:
        start = datetime.strptime(str(start_text), _STAMP)
        end = datetime.strptime(str(end_text), _STAMP)
    except (TypeError, ValueError) as exc:
        raise ValueError("start and end must be YYYY-MM-DD") from exc
    if end < start:
        raise ValueError("end date is before the start date")
    if (end - start).days + 1 > _MAX_DAYS:
        raise ValueError("keep the period to 31 days or less")
    return start, end


def _points(place: dict, scale: str, preset: str) -> list[dict]:
    lat = float(place.get("lat"))
    lon = float(place.get("lon"))
    if not -90.0 <= lat <= 90.0 or not -180.0 <= lon <= 180.0:
        raise ValueError("latitude or longitude is out of range")
    label = str(place.get("label") or place.get("name") or "Selected point")
    anchor = {"name": label, "lat": lat, "lon": lon, "preset": preset}
    if scale != "country":
        return [anchor]
    country_id = place.get("country_id")
    cities = []
    if country_id:
        try:
            cities = by_id(str(country_id))["cities"]
        except KeyError:
            cities = []
    if not cities:
        cities = locate(lat, lon).get("cities") or []
    if not cities:
        return [anchor]
    return [
        {"name": city["name"], "lat": float(city["lat"]), "lon": float(city["lon"]), "preset": city.get("preset") or "HD"}
        for city in cities[:8]
    ]


def _index_series(series) -> dict:
    if not series:
        return {}
    if not isinstance(series, list):
        raise ValueError("series must be a list")
    if len(series) > 8:
        raise ValueError("at most 8 places in one run")
    indexed = {}
    for item in series:
        if not isinstance(item, dict):
            raise ValueError("each series entry must be an object")
        name = str(item.get("name") or "")
        indexed[name] = item
    return indexed


def _rows_for(point: dict, supplied: dict, start: datetime, end: datetime) -> tuple[list[dict], str]:
    item = supplied.get(point["name"])
    if item is None and len(supplied) == 1:
        item = next(iter(supplied.values()))
    if item is None:
        return _clear_rows(point["lat"], point["lon"], start, end), "clear-sky"
    rows = _clean_rows(item.get("rows"), point["lat"], point["lon"])
    return rows, "archive"


def _clean_rows(rows, lat: float, lon: float) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("downloaded forcing has no hourly rows")
    if len(rows) > 24 * _MAX_DAYS:
        raise ValueError("forcing is longer than 31 days")
    cleaned = []
    for raw in rows:
        if not isinstance(raw, dict):
            raise ValueError("each forcing row must be an object")
        if raw.get("tair_c") is None:
            continue
        tair = float(raw["tair_c"])
        sw = max(0.0, float(raw.get("sw_down") or 0.0))
        sw_dir = raw.get("sw_dir")
        sw_dif = raw.get("sw_dif")
        if sw_dir is None:
            sw_dir = 0.8 * sw
            sw_dif = 0.2 * sw
        rh = float(raw.get("rh", 0.55))
        if rh > 1.0:
            rh = rh / 100.0
        wind = float(raw.get("wind", 2.5))
        if wind > 40.0:
            wind = wind / 3.6
        stamp = str(raw.get("time") or "")
        hour, doy, zenith = _sun(stamp, lat, lon, raw.get("hour"))
        cleaned.append({
            "time": stamp,
            "hour": hour,
            "doy": doy,
            "tair_c": tair,
            "sw_down": sw,
            "sw_dir": max(0.0, float(sw_dir)),
            "sw_dif": max(0.0, float(sw_dif or 0.0)),
            "wind": wind,
            "rh": rh,
            "precip_mm": max(0.0, float(raw.get("precip_mm") or 0.0)),
            "zenith_deg": zenith,
        })
    if not cleaned:
        raise ValueError("downloaded forcing has no temperatures")
    return cleaned


def _clear_rows(lat: float, lon: float, start: datetime, end: datetime) -> list[dict]:
    rows = []
    day = start
    while day <= end:
        doy = day.timetuple().tm_yday
        season = math.cos(2.0 * math.pi * (doy - 200) / 365.0)
        latitude = math.radians(lat)
        t_mean = 26.0 * math.cos(latitude) + 5.0 * season * max(0.25, math.cos(latitude))
        for hour_utc in range(24):
            local = (hour_utc + lon / 15.0) % 24.0
            mu, sw_dir, sw_dif = solar_hour(lat, doy, local)
            tair = t_mean + 6.0 * math.cos(2.0 * math.pi * (local - 15.0) / 24.0)
            rows.append({
                "time": day.strftime(_STAMP) + f"T{hour_utc:02d}:00",
                "hour": local,
                "doy": doy,
                "tair_c": tair,
                "sw_down": sw_dir + sw_dif,
                "sw_dir": sw_dir,
                "sw_dif": sw_dif,
                "wind": 2.5,
                "rh": 0.55,
                "precip_mm": 0.0,
                "zenith_deg": math.degrees(mu),
            })
        day += timedelta(days=1)
    return rows


def _sun(stamp: str, lat: float, lon: float, fallback_hour) -> tuple[float, int, float]:
    try:
        when = datetime.fromisoformat(stamp.replace("Z", ""))
    except ValueError:
        hour = float(fallback_hour if fallback_hour is not None else 12)
        mu, _, _ = solar_hour(lat, 196, hour)
        return hour % 24.0, 196, math.degrees(mu)
    doy = when.timetuple().tm_yday
    local = (when.hour + when.minute / 60.0 + lon / 15.0) % 24.0
    mu, _, _ = solar_hour(lat, doy, local)
    return local, doy, math.degrees(mu)


def _member(point: dict, rows: list[dict], preset: str, source: str, label: str | None = None, overlay: dict | None = None) -> dict:
    temps = [row["tair_c"] for row in rows]
    raw = {
        "lat": point["lat"],
        "t_mean_c": sum(temps) / len(temps),
        "doy": rows[len(rows) // 2]["doy"],
    }
    raw.update({key: value for key, value in PRESETS[preset].items() if key != "label"})
    if overlay:
        for key in ("canyon_hwr", "ht_roof", "wtlunit_roof", "wtroad_perv", "alb_roof", "alb_wall", "alb_improad", "alb_perroad"):
            if overlay.get(key) is not None:
                raw[key] = overlay[key]
        preset = "USURF"
        label = overlay.get("label") or "U-Surf 1 km"
    raw["preset"] = "HD" if preset == "USURF" else preset
    params = normalize(raw)
    state = initial_state(params)
    series = []
    for weather in rows + rows:
        spun = step_hour(state, float(weather["hour"]), params, weather)
        state = spun["state"]
        series.append(spun)
    kept = series[-len(rows):]
    slim = _thin([
        {
            "time": src.get("time") or "",
            "t_air_c": round(hour["t_air_c"], 2),
            "t_canyon_c": round(hour["t_canyon_c"], 2),
            "t_rural_c": round(hour["t_rural_c"], 2),
            "t_roof_c": round(hour["t_roof_c"], 2),
            "t_building_c": round(hour["t_building_c"], 2),
            "uhi_canyon_c": round(hour["uhi_canyon_c"], 2),
            "qh": round(hour["qh"], 1),
            "qe": round(hour["qe"], 1),
            "sw_down": round(hour["sw_down"], 1),
            "rh_pct": round(float(src.get("rh", 0.55)) * 100.0, 1),
            "wind": round(float(src.get("wind", 0.0)), 2),
            "precip_mm": round(float(src.get("precip_mm") or 0.0), 2),
        }
        for src, hour in zip(rows, kept)
    ])
    air_err = abs(kept[0]["t_air_c"] - rows[0]["tair_c"]) if kept and rows else None
    return {
        "name": point["name"] if overlay else (label or point["name"]),
        "place": point["name"],
        "lat": point["lat"],
        "lon": point["lon"],
        "preset": "USURF" if overlay else preset,
        "preset_label": (overlay.get("label") if overlay else (label or PRESETS[preset]["label"])),
        "source": source,
        "surface": _surface_card(params, overlay),
        "checks": {
            "air_follows_forcing": air_err is not None and air_err < 0.05,
            "air_error_c": None if air_err is None else round(air_err, 4),
            "n_hours": len(rows),
        },
        "stats": _stats(slim),
        "hours": slim,
    }


def _thin(rows: list[dict]) -> list[dict]:
    if len(rows) <= 192:
        return rows
    stride = max(1, math.ceil(len(rows) / 168))
    return rows[::stride]


def _stats(rows: list[dict]) -> dict:
    def mean(key: str) -> float:
        return round(sum(row[key] for row in rows) / len(rows), 2)

    return {
        "mean_air_c": mean("t_air_c"),
        "mean_canyon_c": mean("t_canyon_c"),
        "mean_rural_c": mean("t_rural_c") if rows and "t_rural_c" in rows[0] else None,
        "mean_roof_c": mean("t_roof_c") if rows and "t_roof_c" in rows[0] else None,
        "mean_uhi_c": mean("uhi_canyon_c"),
        "peak_canyon_c": round(max(row["t_canyon_c"] for row in rows), 2),
        "mean_qh": mean("qh") if rows and "qh" in rows[0] else None,
        "mean_rh_pct": mean("rh_pct") if rows and "rh_pct" in rows[0] else None,
        "mean_wind": mean("wind") if rows and "wind" in rows[0] else None,
    }


def _mean_stats(rows: list[dict]) -> dict:
    def mean(key: str) -> float:
        return round(sum(row[key] for row in rows) / len(rows), 2)

    keys = [
        "mean_air_c",
        "mean_canyon_c",
        "mean_rural_c",
        "mean_roof_c",
        "mean_uhi_c",
        "peak_canyon_c",
        "mean_qh",
        "mean_rh_pct",
        "mean_wind",
    ]
    return {key: mean(key) for key in keys if key in rows[0] and rows[0][key] is not None}


def _composite(members: list[dict]) -> dict:
    length = min(len(item["hours"]) for item in members)
    hours = []
    for index in range(length):
        bucket = {"time": members[0]["hours"][index]["time"]}
        for key in HOUR_KEYS:
            total = 0.0
            for member in members:
                total += WEIGHTS[member["preset"]] * member["hours"][index][key]
            bucket[key] = round(total, 2)
        hours.append(bucket)
    return {"name": "City mix", "weights": WEIGHTS, "stats": _stats(hours), "hours": hours}


def _surface_card(params: dict, overlay: dict | None) -> dict:
    card = {
        "preset": "USURF" if overlay else params.get("preset") or "HD",
        "label": (overlay or {}).get("label") or PRESETS.get(str(params.get("preset") or "HD"), {}).get("label") or "Urban canyon",
        "canyon_hwr": round(params["canyon_hwr"], 3),
        "ht_roof": round(params["ht_roof"], 2),
        "wtlunit_roof": round(params["wtlunit_roof"], 3),
        "wtroad_perv": round(params["wtroad_perv"], 3),
        "alb_roof": round(params["alb_roof"], 3),
        "alb_wall": round(params["alb_wall"], 3),
        "alb_improad": round(params["alb_improad"], 3),
        "alb_perroad": round(params["alb_perroad"], 3),
        "kind": (overlay or {}).get("kind")
        or "Urban canyon morphology and fabric albedo. Not a satellite land-cover map.",
    }
    if overlay:
        for key in ("source", "class", "lat", "lon", "row", "column", "wind_hgt_canyon", "path", "citation", "search_radius_px"):
            if overlay.get(key) is not None:
                card[key] = overlay[key]
    return card


def _store(point: dict, start: datetime, rows: list[dict], source: str, downloaded=None) -> dict:
    if downloaded and downloaded.get("path"):
        return {
            "id": None,
            "label": f"{point['name']} {start.strftime(_STAMP)} ({source})",
            "path": downloaded.get("path"),
            "csv": downloaded.get("path", "").replace(".json", ".csv"),
            "cached": bool(downloaded.get("cached")),
            "provider": downloaded.get("provider"),
            "kind": "forcing",
        }
    if source != "archive":
        return {
            "id": None,
            "label": f"{point['name']} {start.strftime(_STAMP)} (clear-sky)",
            "kind": "forcing",
            "cached": False,
            "provider": "Clear-sky diagnostic forcing",
        }
    end_s = str((rows[-1] or {}).get("time") or "")[:10] or start.strftime(_STAMP)
    stored = save_forcing(
        point["lat"],
        point["lon"],
        start.strftime(_STAMP),
        end_s,
        rows,
        "Open-Meteo ERA5 hourly archive",
        name=point["name"],
        source="open-meteo",
    )
    return stored


def _checks(members: list[dict], weather: str, surface_mode: str = "preset") -> dict:
    if not members:
        return {}
    first = members[0]
    return {
        "air_follows_forcing": all(item.get("checks", {}).get("air_follows_forcing") for item in members),
        "n_hours": first.get("checks", {}).get("n_hours"),
        "forcing": weather,
        "physics": "CLMU TN 2.16 Python canyon with ctsm5.4.069 building controls (not Fortran multi-layer CLM)",
        "surface": (
            "U-Surf 1 km morphology sampled at each city"
            if surface_mode == "usurf"
            else "canyon H/W, roof fraction, height, albedo — urban fabric, not land cover"
        ),
    }


def _note(scale: str, weather: str, surface_mode: str = "preset") -> str:
    origin = (
        "Forcing is Open-Meteo ERA5 hourly weather, stored under library/forcing/era5 by coordinates and dates."
        if weather == "archive"
        else "Forcing is a clear-sky estimate from latitude and day of year — not observations."
    )
    if surface_mode == "usurf":
        fabric = {
            "point": " Surface is the U-Surf 1 km cell at this coordinate.",
            "district": " Surface is the U-Surf 1 km cell at this place.",
            "city": " Surface is the U-Surf 1 km cell for the city centre.",
            "country": " Each city uses its own U-Surf 1 km morphology and its own weather.",
        }[scale]
    else:
        fabric = {
            "point": " Surface is the canyon fabric you picked (H/W, roof height, albedo).",
            "district": " Open, dense, and tall canyons share the same weather, so the difference is the street form.",
            "city": " The city trace weights open streets 50%, dense streets 35%, and tall streets 15%.",
            "country": " Each city is one local-fabric column. This is a sample of cities, not a gridded national integral.",
        }[scale]
    return origin + fabric
