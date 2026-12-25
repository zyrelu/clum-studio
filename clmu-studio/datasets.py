"""Uploaded forcing files for the CLMU column and JULES point runs."""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("STUDIO_DATA_DIR") or (ROOT / "datasets"))
JULES_ROOT = Path(os.environ.get("JULES_ROOT") or (ROOT.parent / "jules"))
_KCL_FORCING = JULES_ROOT / "example" / "forcing_data" / "UK-KingsCollege_era5_ml134_point_forcing_201103-201401.nc"
BUILTIN = {
    "id": "kcl-era5",
    "kind": "netcdf",
    "label": "Kings College ERA5",
    "filename": "UK-KingsCollege_era5_ml134_point_forcing_201103-201401.nc",
    "path": str(_KCL_FORCING),
    "builtin": True,
}

_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,48}$")
_MAX_BYTES = 80 * 1024 * 1024


def list_datasets() -> list[dict]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rows = [_public(BUILTIN)]
    for path in sorted(DATA_DIR.glob("*.json")):
        meta = json.loads(path.read_text())
        if str(meta.get("id") or path.stem).startswith("globe-"):
            continue
        if _locate(meta) is not None:
            rows.append(_public(meta))
    return rows


def resolve(dataset_id: str) -> dict:
    if dataset_id == BUILTIN["id"]:
        if not Path(BUILTIN["path"]).is_file():
            raise FileNotFoundError(BUILTIN["path"])
        return dict(BUILTIN)
    path = DATA_DIR / f"{dataset_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"unknown dataset {dataset_id}")
    meta = json.loads(path.read_text())
    located = _locate(meta)
    if located is None:
        raise FileNotFoundError(meta["path"])
    if str(located) != str(meta.get("path")):
        meta = {**meta, "path": str(located)}
    return meta


def _locate(meta: dict) -> Path | None:
    """Find the dataset file, tolerating a moved data dir (container volumes).

    The stored path may come from another machine (/home/..., /datadisk1/...);
    fall back to the same file name under DATA_DIR.
    """
    raw = str(meta.get("path") or "")
    candidates: list[Path] = []
    if raw:
        candidates.append(Path(raw))
    for name in (meta.get("filename"), raw and Path(raw).name):
        if name:
            candidates.append(DATA_DIR / Path(str(name)).name)
    for path in candidates:
        if path.is_file():
            return path
    return None


def save_upload(filename: str, content: bytes, dataset_id: str | None = None) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if len(content) > _MAX_BYTES:
        raise ValueError("dataset is larger than 80 MB")
    if not content:
        raise ValueError("dataset file is empty")
    suffix = Path(filename or "").suffix.lower()
    if suffix not in {".nc", ".nc4", ".csv"}:
        raise ValueError("upload a NetCDF forcing file (.nc) or an hourly CSV")
    kind = "csv" if suffix == ".csv" else "netcdf"
    if kind == "csv":
        parse_csv_text(content.decode("utf-8-sig"))
    stem = dataset_id or _stem(filename)
    if not _ID.match(stem):
        raise ValueError("dataset id must start with a letter and use letters, numbers, _ or -")
    if stem == BUILTIN["id"]:
        raise ValueError("that dataset id is reserved")
    target = DATA_DIR / f"{stem}{suffix}"
    target.write_bytes(content)
    meta = {
        "id": stem,
        "kind": kind,
        "label": Path(filename).name,
        "filename": Path(filename).name,
        "path": str(target.resolve()),
        "bytes": len(content),
        "builtin": False,
    }
    (DATA_DIR / f"{stem}.json").write_text(json.dumps(meta, indent=2))
    return _public(meta)


def save_generated_csv(dataset_id: str, label: str, rows: list[dict]) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not _ID.match(dataset_id):
        raise ValueError("dataset id must start with a letter and use letters, numbers, _ or -")
    if dataset_id == BUILTIN["id"]:
        raise ValueError("that dataset id is reserved")
    if not rows:
        raise ValueError("forcing series is empty")
    path = DATA_DIR / f"{dataset_id}.csv"
    fields = ["time", "hour", "tair_c", "sw_down", "sw_dir", "sw_dif", "wind", "rh"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fields})
    meta = {
        "id": dataset_id,
        "kind": "csv",
        "label": label,
        "filename": path.name,
        "path": str(path.resolve()),
        "bytes": path.stat().st_size,
        "builtin": False,
    }
    (DATA_DIR / f"{dataset_id}.json").write_text(json.dumps(meta, indent=2))
    return _public(meta)


def load_csv(dataset_id: str) -> list[dict]:
    meta = resolve(dataset_id)
    if meta["kind"] != "csv":
        raise ValueError(f"{dataset_id} is a NetCDF file; JULES uses it, the CLMU column uses CSV")
    return parse_csv_text(Path(meta["path"]).read_text(encoding="utf-8-sig"))


def parse_csv_text(text: str) -> list[dict]:
    reader = csv.DictReader(_lines(text))
    if reader.fieldnames is None:
        raise ValueError("CSV needs a header row")
    fields = {name.strip().lower(): name for name in reader.fieldnames}
    if "tair_c" not in fields or "sw_down" not in fields:
        raise ValueError("CSV header must include tair_c and sw_down")
    rows = []
    for index, raw in enumerate(reader):
        if not any((value or "").strip() for value in raw.values()):
            continue
        row = {
            "hour": _number(raw, fields, "hour", float(index % 24)),
            "tair_c": _number(raw, fields, "tair_c"),
            "sw_down": _number(raw, fields, "sw_down"),
        }
        for key in ("lw_down", "wind", "rh", "sw_dir", "sw_dif", "zenith_deg"):
            if key in fields and (raw.get(fields[key]) or "").strip():
                row[key] = _number(raw, fields, key)
        rows.append(row)
        if len(rows) > 24 * 366:
            raise ValueError("CSV is longer than one year of hourly rows")
    if not rows:
        raise ValueError("CSV has no data rows")
    return rows


def _lines(text: str):
    for line in text.splitlines():
        if line.strip():
            yield line


def _number(raw: dict, fields: dict, key: str, default=None) -> float:
    if key not in fields:
        if default is None:
            raise ValueError(f"CSV is missing {key}")
        return float(default)
    value = float(raw[fields[key]])
    if key == "rh" and value > 1.0:
        value = value / 100.0
    return value


def _stem(filename: str) -> str:
    stem = Path(filename or "upload").stem
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-_")
    if not stem or not stem[0].isalpha():
        stem = "upload-" + stem
    return stem[:48]


def _public(meta: dict) -> dict:
    return {
        "id": meta["id"],
        "kind": meta["kind"],
        "label": meta["label"],
        "filename": meta["filename"],
        "bytes": meta.get("bytes"),
        "builtin": bool(meta.get("builtin")),
    }
