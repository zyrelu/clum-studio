"""Read JULES NetCDF output back as JSON-friendly records."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import xarray as xr


def list_outputs(case_dir: Path) -> dict:
    output_dir = case_dir / "output"
    if not output_dir.is_dir():
        return {"output_dir": str(output_dir), "files": []}

    files = []
    for path in sorted(output_dir.glob("*.nc")):
        entry = {
            "name": path.name,
            "path": str(path),
            "bytes": path.stat().st_size,
            "variables": [],
        }
        try:
            with xr.open_dataset(path) as ds:
                entry["variables"] = [
                    {
                        "name": name,
                        "dims": list(array.dims),
                        "shape": list(array.shape),
                        "units": str(array.attrs.get("units", "")),
                        "long_name": str(array.attrs.get("long_name", "")),
                    }
                    for name, array in ds.data_vars.items()
                    if name != "time_bounds"
                ]
        except Exception as exc:  # noqa: BLE001 - report unreadable files
            entry["error"] = str(exc)
        files.append(entry)
    return {"output_dir": str(output_dir), "files": files}


def read_series(
    case_dir: Path,
    variable: str,
    *,
    file_name: str | None = None,
    tile: int | None = None,
    start: int = 0,
    limit: int = 200,
) -> dict:
    path = _resolve_output(case_dir, file_name, variable)
    with xr.open_dataset(path) as ds:
        if variable not in ds:
            known = [name for name in ds.data_vars if name != "time_bounds"]
            raise KeyError(f"{variable!r} is not in {path.name}; known: {known}")
        array = ds[variable]
        for dim in ("y", "x"):
            if dim in array.dims and array.sizes[dim] == 1:
                array = array.isel({dim: 0})
        tile_index = tile
        if "tile" in array.dims:
            tile_index = 0 if tile is None else tile
            if tile_index < 0 or tile_index >= array.sizes["tile"]:
                raise IndexError(
                    f"tile {tile_index} is outside 0..{array.sizes['tile'] - 1}"
                )
            array = array.isel(tile=tile_index)
        if "time" not in array.dims:
            values = _json_ready(array.values)
            return {
                "file": path.name,
                "variable": variable,
                "units": str(array.attrs.get("units", "")),
                "long_name": str(array.attrs.get("long_name", "")),
                "values": values,
            }

        total = int(array.sizes["time"])
        start = max(0, start)
        if limit <= 0:
            stop = total
        else:
            stop = min(total, start + limit)
        sliced = array.isel(time=slice(start, stop))
        times = [
            str(item)[:19]
            for item in np.asarray(ds["time"].values[start:stop]).reshape(-1)
        ]
        return {
            "file": path.name,
            "variable": variable,
            "units": str(array.attrs.get("units", "")),
            "long_name": str(array.attrs.get("long_name", "")),
            "tile": tile_index,
            "start": start,
            "count": int(stop - start),
            "total": total,
            "time": times,
            "values": _json_ready(sliced.values),
        }


def _resolve_output(case_dir: Path, file_name: str | None, variable: str) -> Path:
    output_dir = case_dir / "output"
    if file_name:
        path = (output_dir / file_name).resolve()
        if output_dir.resolve() not in path.parents:
            raise ValueError("file must stay inside the case output directory")
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    candidates = sorted(output_dir.glob("*.nc"))
    for path in candidates:
        if "hourly_output" in path.name:
            return path
    for path in candidates:
        try:
            with xr.open_dataset(path) as ds:
                if variable in ds:
                    return path
        except OSError:
            continue
    raise FileNotFoundError(f"no NetCDF output in {output_dir}")


CHART_VARIABLES = ("t1p5m_gb", "tstar_gb", "ftl_gb", "rad_net")


def read_chart(case_dir: Path, variable: str, *, max_points: int = 480) -> dict:
    """Downsampled time series plus the mean hour-of-day cycle."""
    path = _resolve_output(case_dir, None, variable)
    with xr.open_dataset(path) as ds:
        if variable not in ds:
            known = [name for name in ds.data_vars if name != "time_bounds"]
            raise KeyError(f"{variable!r} is not in {path.name}; known: {known}")
        array = _collapse_space(ds[variable])
        if "time" not in array.dims:
            raise KeyError(f"{variable!r} has no time dimension")
        units = str(array.attrs.get("units", ""))
        long_name = str(array.attrs.get("long_name", variable))
        values = np.asarray(array.values, dtype=float).reshape(-1)
        times = [str(item)[:19] for item in np.asarray(ds["time"].values).reshape(-1)]
        if units.lower() in {"k", "kelvin"}:
            values = values - 273.15
            units = "°C"
        sampled_time, sampled_values = _downsample(times, values, max_points)
        hours, diurnal = _diurnal(times, values)
        return {
            "file": path.name,
            "variable": variable,
            "long_name": long_name,
            "units": units,
            "total": int(values.size),
            "time": sampled_time,
            "values": sampled_values,
            "hours": hours,
            "diurnal": diurnal,
        }


def read_charts(case_dir: Path, variables: tuple[str, ...] | None = None) -> dict:
    panels = []
    missing = []
    for name in variables or CHART_VARIABLES:
        try:
            panels.append(read_chart(case_dir, name))
        except KeyError:
            missing.append(name)
    return {"panels": panels, "missing": missing}


def _collapse_space(array: xr.DataArray) -> xr.DataArray:
    for dim in ("y", "x"):
        if dim in array.dims and array.sizes[dim] == 1:
            array = array.isel({dim: 0})
    other = [dim for dim in array.dims if dim != "time"]
    if other:
        array = array.mean(dim=other, skipna=True)
    return array


def _downsample(times: list[str], values: np.ndarray, max_points: int):
    count = int(values.size)
    if count <= max_points:
        return times, [_number(value) for value in values]
    edges = np.linspace(0, count, max_points + 1, dtype=int)
    sampled_time = []
    sampled_values = []
    for index in range(max_points):
        start, stop = int(edges[index]), int(edges[index + 1])
        if stop <= start:
            continue
        chunk = values[start:stop]
        finite = chunk[np.isfinite(chunk)]
        sampled_time.append(times[start])
        sampled_values.append(None if finite.size == 0 else round(float(finite.mean()), 4))
    return sampled_time, sampled_values


def _diurnal(times: list[str], values: np.ndarray):
    totals = np.zeros(24)
    counts = np.zeros(24)
    for stamp, value in zip(times, values):
        if not np.isfinite(value) or len(stamp) < 13:
            continue
        hour = int(stamp[11:13])
        if 0 <= hour <= 23:
            totals[hour] += value
            counts[hour] += 1
    hours = list(range(24))
    means = [
        None if counts[hour] == 0 else round(float(totals[hour] / counts[hour]), 4)
        for hour in hours
    ]
    return hours, means


def _number(value):
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), 4)


def _json_ready(values):
    array = np.asarray(values)
    if np.issubdtype(array.dtype, np.floating):
        data = np.where(np.isfinite(array), array, None)
        return data.tolist()
    return array.tolist()
