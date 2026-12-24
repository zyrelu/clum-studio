"""Sample U-Surf 1 km urban morphology (Zenodo 11247599, Li et al. ESSD 2025).

Each city is a 1 km grid cell: roof height, canyon H/W, roof fraction, and
pervious-road fraction. Albedo and emissivity are taken from the nearest
CLMU density class because the albedo GeoTIFFs are not on this disk.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import tifffile as tf

from clmu_column import PRESETS
from library import load_surface, save_surface

ROOT = Path(__file__).resolve().parent
CODE = ROOT.parent
USURF_DIR = Path(
    os.environ.get(
        "USURF_DIR",
        CODE / "urban-climate-bridge" / "results" / "network21",
    )
)
LAYERS = ("HT_ROOF", "CANYON_HWR", "WTLUNIT_ROOF", "WTROAD_PERV")
_KEYS = {
    "HT_ROOF": "ht_roof",
    "CANYON_HWR": "canyon_hwr",
    "WTLUNIT_ROOF": "wtlunit_roof",
    "WTROAD_PERV": "wtroad_perv",
}
_RANGE = {
    "HT_ROOF": (3.0, 150.0),
    "CANYON_HWR": (0.1, 8.0),
    "WTLUNIT_ROOF": (0.05, 0.95),
    "WTROAD_PERV": (0.0, 0.95),
}
_MAX_RADIUS = 8
_LAYERS: dict[str, "_Layer"] = {}


class _Layer:
    def __init__(self, path: Path):
        self.path = path
        self.tiff = tf.TiffFile(path)
        page = self.tiff.pages[0]
        dx, dy, _ = page.tags[33550].value
        x0, y0 = page.tags[33922].value[3:5]
        self.page = page
        self.dx = float(dx)
        self.dy = float(dy)
        self.x0 = float(x0)
        self.y0 = float(y0)
        self.nrows = int(page.shape[0])
        self.ncols = int(page.shape[1])
        self.handle = path.open("rb")
        self.rows: dict[int, np.ndarray] = {}

    def index(self, lat: float, lon: float) -> tuple[int, int]:
        row = int((self.y0 - lat) / self.dy)
        col = int((lon - self.x0) / self.dx)
        return row, col

    def centre(self, row: int, col: int) -> tuple[float, float]:
        return self.y0 - (row + 0.5) * self.dy, self.x0 + (col + 0.5) * self.dx

    def pixel(self, row: int, col: int) -> tuple[float, float] | None:
        if not (0 <= row < self.nrows and 0 <= col < self.ncols):
            return None
        band = self._row(row)
        if col >= band.shape[0]:
            return None
        value = float(band[col, 0])
        qc = float(band[col, 1])
        return value, qc

    def _row(self, row: int) -> np.ndarray:
        cached = self.rows.get(row)
        if cached is not None:
            return cached
        page = self.page
        self.handle.seek(page.dataoffsets[row])
        blob = self.handle.read(page.databytecounts[row])
        decoded = page.decode(blob, row)[0]
        band = np.asarray(decoded).reshape(-1, page.samplesperpixel)
        self.rows[row] = band
        if len(self.rows) > 48:
            oldest = next(iter(self.rows))
            if oldest != row:
                self.rows.pop(oldest, None)
        return band


def available() -> bool:
    return all((USURF_DIR / f"{name}.tif").is_file() for name in LAYERS)


def lookup(lat: float, lon: float, name: str = "") -> dict:
    cached = load_surface(lat, lon)
    if cached and cached.get("ht_roof") is not None:
        return cached
    if not available():
        raise FileNotFoundError(
            "U-Surf GeoTIFFs were not found in "
            + str(USURF_DIR)
            + ". Set USURF_DIR or keep the network21 1 km layers."
        )
    sampled = _sample(lat, lon)
    sampled["place"] = name
    return save_surface(lat, lon, sampled)


def _layer(name: str) -> _Layer:
    layer = _LAYERS.get(name)
    if layer is None:
        path = USURF_DIR / f"{name}.tif"
        if not path.is_file():
            raise FileNotFoundError(path)
        layer = _Layer(path)
        _LAYERS[name] = layer
    return layer


def _sample(lat: float, lon: float) -> dict:
    roof = _layer("HT_ROOF")
    row0, col0 = roof.index(lat, lon)
    best = None
    best_score = 10**9
    for radius in range(_MAX_RADIUS + 1):
        for dr in range(-radius, radius + 1):
            span = range(-radius, radius + 1) if abs(dr) == radius else (-radius, radius)
            for dc in span:
                candidate = _read_cell(row0 + dr, col0 + dc)
                if candidate is None:
                    continue
                score = dr * dr + dc * dc
                if score < best_score:
                    best = candidate
                    best_score = score
                    if score == 0:
                        return _pack(best, lat, lon, radius)
        if best is not None:
            return _pack(best, lat, lon, radius)
    raise ValueError(
        f"No U-Surf urban cell within ~{_MAX_RADIUS} km of {lat:.4f}, {lon:.4f}."
    )


def _read_cell(row: int, col: int) -> dict | None:
    values = {}
    qc = {}
    for name in LAYERS:
        pixel = _layer(name).pixel(row, col)
        if pixel is None:
            return None
        value, flag = pixel
        lo, hi = _RANGE[name]
        if not math.isfinite(value) or value < lo or value > hi:
            return None
        values[name] = value
        qc[name] = flag
    roof = _layer("HT_ROOF")
    glat, glon = roof.centre(row, col)
    return {"values": values, "qc": qc, "row": row, "column": col, "lat": glat, "lon": glon}


def _pack(cell: dict, lat: float, lon: float, radius: int) -> dict:
    values = cell["values"]
    ht = round(float(values["HT_ROOF"]), 2)
    hwr = round(float(values["CANYON_HWR"]), 3)
    roof_frac = round(float(values["WTLUNIT_ROOF"]), 3)
    perv = round(float(values["WTROAD_PERV"]), 3)
    klass = _density_class(ht, hwr)
    extras = {key: value for key, value in PRESETS[klass].items() if key != "label"}
    packed = {
        "source": "U-Surf 1 km",
        "preset": "USURF",
        "label": f"U-Surf 1 km ({PRESETS[klass]['label'].lower()})",
        "class": klass,
        "kind": (
            "U-Surf 1 km urban morphology (Li et al., ESSD 2025; Zenodo 11247599). "
            "Albedo and emissivity come from the nearest density class. "
            "This is canyon fabric, not a land-cover map."
        ),
        "ht_roof": ht,
        "canyon_hwr": hwr,
        "wtlunit_roof": roof_frac,
        "wtroad_perv": perv,
        "wind_hgt_canyon": round(ht / 2.0, 2),
        "alb_roof": extras["alb_roof"],
        "alb_wall": extras["alb_wall"],
        "alb_improad": extras["alb_improad"],
        "alb_perroad": extras["alb_perroad"],
        "lat": round(cell["lat"], 5),
        "lon": round(cell["lon"], 5),
        "row": cell["row"],
        "column": cell["column"],
        "search_radius_px": radius,
        "qc": {key: round(flag, 1) for key, flag in cell["qc"].items()},
        "citation": "https://essd.copernicus.org/articles/17/2147/2025/",
    }
    packed.update({_KEYS[name]: packed[_KEYS[name]] for name in LAYERS})
    return packed


def _density_class(ht: float, hwr: float) -> str:
    if hwr >= 2.5 or ht >= 40.0:
        return "TBD"
    if hwr >= 1.0 or ht >= 15.0:
        return "HD"
    return "MD"
