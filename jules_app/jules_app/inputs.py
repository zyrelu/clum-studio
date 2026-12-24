"""Read the meteorological forcing file that JULES will be driven with."""

from __future__ import annotations

from pathlib import Path

import xarray as xr

from .settings import DEFAULT_FORCING

FORCING_VARS = (
    "SwDown",
    "LwDown",
    "Tair",
    "Qair",
    "Pstar",
    "Precip",
    "Wind",
)


def inspect_forcing(path: Path | None = None) -> dict:
    """Summarise a point forcing NetCDF without loading the whole series."""
    forcing = Path(path) if path else DEFAULT_FORCING
    if not forcing.is_file():
        raise FileNotFoundError(f"forcing file missing: {forcing}")

    with xr.open_dataset(forcing) as ds:
        missing = [name for name in FORCING_VARS if name not in ds]
        time = ds["time"]
        start = str(time.values.reshape(-1)[0])[:19].replace("T", " ")
        end = str(time.values.reshape(-1)[-1])[:19].replace("T", " ")
        variables = []
        for name in ds.data_vars:
            values = ds[name]
            entry = {
                "name": name,
                "dims": list(values.dims),
                "shape": list(values.shape),
                "dtype": str(values.dtype),
                "required": name in FORCING_VARS,
            }
            units = values.attrs.get("units")
            if units:
                entry["units"] = str(units)
            variables.append(entry)
        latitude = _scalar(ds, "latitude")
        longitude = _scalar(ds, "longitude")

    return {
        "path": str(forcing.resolve()),
        "time_start": start,
        "time_end": end,
        "n_times": int(time.size),
        "latitude": latitude,
        "longitude": longitude,
        "required_variables": list(FORCING_VARS),
        "missing_variables": missing,
        "variables": variables,
    }


def _scalar(ds: xr.Dataset, name: str):
    if name not in ds:
        return None
    value = ds[name].values.reshape(-1)
    if value.size == 0:
        return None
    return float(value[0])
