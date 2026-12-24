"""Forcing series and versioned surface-parameter sets for the demo workbench."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from datasets import DATA_DIR, load_csv, resolve

STORE = DATA_DIR / "surface_sets.json"
STAMP = "%Y-%m-%d %H:%M:%S"

KCL_URBAN = {
    "id": "kcl-urban",
    "label": "Kings College urban",
    "builtin": True,
    "source": "JULES urban_properties for the Kings College point",
    "groups": [
        {
            "id": "geometry",
            "label": "Geometry",
            "fields": [
                {"key": "wrr", "label": "Canyon fraction W/R", "value": 0.60, "unit": ""},
                {"key": "hwr", "label": "Height-to-width ratio", "value": 1.13, "unit": "H/W"},
                {"key": "hgt", "label": "Building height", "value": 21.3, "unit": "m"},
            ],
        },
        {
            "id": "radiation",
            "label": "Radiation",
            "fields": [
                {"key": "albwl", "label": "Wall albedo", "value": 0.375, "unit": ""},
                {"key": "albrd", "label": "Road albedo", "value": 0.08, "unit": ""},
                {"key": "emisw", "label": "Wall emissivity", "value": 0.875, "unit": ""},
                {"key": "emisr", "label": "Road emissivity", "value": 0.95, "unit": ""},
            ],
        },
        {
            "id": "energy",
            "label": "Energy",
            "fields": [
                {"key": "anthrop_heat_scale", "label": "Anthropogenic heat scale", "value": 1.0, "unit": ""},
                {"key": "moruses", "label": "MORUSES canyon physics", "value": 1, "unit": "on/off"},
                {"key": "empirical", "label": "Empirical morphology", "value": 1, "unit": "on/off"},
            ],
        },
    ],
}


def list_surface_sets() -> list[dict]:
    return [KCL_URBAN, *_saved()]


def get_surface_set(set_id: str) -> dict:
    for item in list_surface_sets():
        if item["id"] == set_id:
            return item
    raise FileNotFoundError(f"unknown surface set {set_id}")


def save_surface_set(payload: dict) -> dict:
    set_id = str(payload.get("id") or "").strip()
    if not set_id or set_id == KCL_URBAN["id"]:
        raise ValueError("choose a new id; the Kings College set stays fixed")
    if not set_id[0].isalpha() or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for ch in set_id):
        raise ValueError("surface set id must start with a letter and use letters, numbers, _ or -")
    groups = payload.get("groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("a surface set needs geometry, radiation and energy fields")
    item = {
        "id": set_id,
        "label": str(payload.get("label") or set_id),
        "builtin": False,
        "source": "saved from the workbench",
        "groups": groups,
    }
    saved = [row for row in _saved() if row["id"] != set_id]
    saved.append(item)
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(saved, indent=2))
    return item


def present_surface_set(set_id: str, mode: str) -> dict:
    """Return the set with energy flags overridden by the selected run mode."""
    base = json.loads(json.dumps(get_surface_set(set_id)))
    note = ""
    if mode == "urban_fabric":
        _set_field(base, "anthrop_heat_scale", 0.0)
        note = "This mode turns anthropogenic heat off. Geometry and albedo stay as stored."
    elif mode == "urban_simple":
        _set_field(base, "anthrop_heat_scale", 0.0)
        _set_field(base, "moruses", 0)
        _set_field(base, "empirical", 0)
        note = "This mode uses the fixed canyon dimensions and turns MORUSES off."
    elif mode == "urban_heat":
        note = "This mode keeps MORUSES and anthropogenic heat from the stored set."
    elif mode == "clmu":
        note = "CLMU copies height-to-width, building height and albedo from this set. Building controls stay on the column form."
    base["mode"] = mode
    base["mode_note"] = note
    return base


def forcing_series(dataset_id: str, start: str | None = None, end: str | None = None, max_points: int = 480) -> dict:
    meta = resolve(dataset_id)
    if meta["kind"] == "csv":
        return _csv_series(meta, max_points)
    return _netcdf_series(meta, start, end, max_points)


def _saved() -> list[dict]:
    if not STORE.is_file():
        return []
    data = json.loads(STORE.read_text())
    return data if isinstance(data, list) else []


def _set_field(item: dict, key: str, value) -> None:
    for group in item["groups"]:
        for field in group["fields"]:
            if field["key"] == key:
                field["value"] = value
                field["overridden"] = True


def _csv_series(meta: dict, max_points: int) -> dict:
    rows = load_csv(meta["id"])
    times = [f"hour {int(row['hour']):02d}" for row in rows]
    series = {
        "tair_c": [row["tair_c"] for row in rows],
        "sw_down": [row["sw_down"] for row in rows],
        "precip_mm_h": [row.get("precip_mm_h") for row in rows],
        "wind": [row.get("wind") for row in rows],
    }
    present = [name for name, values in series.items() if any(value is not None for value in values)]
    return {
        "dataset": {"id": meta["id"], "label": meta["label"], "kind": "csv"},
        "latitude": None,
        "longitude": None,
        "n_times": len(rows),
        "time_start": times[0],
        "time_end": times[-1],
        "clock": "hour-of-day",
        "present": present,
        "missing": [name for name in ("tair_c", "sw_down", "precip_mm_h", "wind") if name not in present],
        "suggested": {"start": times[0], "end": times[min(len(times) - 1, 24)]},
        "series": _downsample(times, series, max_points),
    }


def _netcdf_series(meta: dict, start: str | None, end: str | None, max_points: int) -> dict:
    import xarray as xr

    with xr.open_dataset(meta["path"]) as ds:
        latitude = float(np.asarray(ds["latitude"].values).reshape(-1)[0]) if "latitude" in ds else None
        longitude = float(np.asarray(ds["longitude"].values).reshape(-1)[0]) if "longitude" in ds else None
        if start or end:
            ds = ds.sel(time=slice(np.datetime64(start or "0001-01-01"), np.datetime64(end or "9999-12-31")))
        times = [str(item)[:19].replace("T", " ") for item in np.asarray(ds["time"].values).reshape(-1)]
        raw = {
            "tair_c": _convert(ds, "Tair", _kelvin_to_celsius),
            "sw_down": _convert(ds, "SwDown", lambda values: values),
            "precip_mm_h": _convert(ds, "Precip", lambda values: values * 3600.0),
            "wind": _convert(ds, "Wind", lambda values: values),
        }
        if end:
            keep = [index for index, stamp in enumerate(times) if stamp < end]
            times = [times[index] for index in keep]
            raw = {
                name: None if values is None else [values[index] for index in keep]
                for name, values in raw.items()
            }
        if not times:
            raise ValueError("that time window contains no forcing steps")
    present = [name for name, values in raw.items() if values is not None]
    file_start, file_end = times[0], times[-1]
    suggested = _suggested_window(times) if not start else {"start": times[0], "end": times[-1]}
    return {
        "dataset": {"id": meta["id"], "label": meta["label"], "kind": "netcdf"},
        "latitude": latitude,
        "longitude": longitude,
        "n_times": len(times),
        "time_start": file_start,
        "time_end": file_end,
        "clock": "utc",
        "present": present,
        "missing": [name for name in ("tair_c", "sw_down", "precip_mm_h", "wind") if name not in present],
        "suggested": suggested,
        "series": _downsample(times, raw, max_points),
    }


def _convert(ds, name: str, transform):
    if name not in ds:
        return None
    values = np.asarray(ds[name].values, dtype=float).reshape(-1)
    values = transform(values)
    return [None if not np.isfinite(value) else round(float(value), 4) for value in values]


def _kelvin_to_celsius(values: np.ndarray) -> np.ndarray:
    finite = values[np.isfinite(values)]
    if finite.size and float(np.median(finite)) > 150.0:
        return values - 273.15
    return values


def _suggested_window(times: list[str]) -> dict:
    start = "2012-04-01 00:00:00"
    if start < times[0] or start > times[-1]:
        start = times[0]
    end_dt = datetime.strptime(start, STAMP) + timedelta(days=7)
    end = end_dt.strftime(STAMP)
    if end > times[-1]:
        end = times[-1]
    return {"start": start, "end": end}


def _downsample(times: list[str], series: dict, max_points: int) -> dict:
    count = len(times)
    if count <= max_points:
        return {"time": times, **series}
    edges = np.linspace(0, count, max_points + 1, dtype=int)
    out_time = []
    out = {name: [] for name in series}
    for index in range(max_points):
        start, stop = int(edges[index]), int(edges[index + 1])
        if stop <= start:
            continue
        out_time.append(times[start])
        for name, values in series.items():
            if values is None:
                out[name].append(None)
                continue
            chunk = [value for value in values[start:stop] if value is not None]
            out[name].append(None if not chunk else round(float(sum(chunk) / len(chunk)), 4))
    return {"time": out_time, **out}
