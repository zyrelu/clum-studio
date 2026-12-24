"""Copy a working JULES case and point it at a new forcing file and run window."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .settings import JULES_ROOT, TEMPLATE_NAMELISTS

_OLD_JULES = "/home/shiqi/shiqi04/zy/jules"


def _replace_assignment(text: str, key: str, value: str, *, quoted: bool) -> str:
    rendered = f"{key}='{value}'" if quoted else f"{key}={value}"
    pattern = rf"(?m)^(\s*){re.escape(key)}\s*=\s*.*$"
    updated, count = re.subn(pattern, rf"\1{rendered}", text, count=1)
    if count != 1:
        raise ValueError(f"namelist key {key!r} was not found")
    return updated


JULES_MODES = {
    "urban_heat": {
        "label": "JULES urban + heat",
        "summary": "Point JULES with the two-tile urban scheme, MORUSES canyon physics, and anthropogenic heat.",
    },
    "urban_fabric": {
        "label": "JULES urban fabric",
        "summary": "Same MORUSES urban tiles, with the anthropogenic heat source turned off.",
    },
    "urban_simple": {
        "label": "JULES simple urban",
        "summary": "Two-tile urban scheme with the canyon dimensions fixed in the case file, and without MORUSES roughness, radiation or storage.",
    },
}


def _drop_assignment(text: str, key: str) -> str:
    return re.sub(rf"(?m)^\s*{re.escape(key)}\s*=.*\n", "", text)


def apply_science_mode(namelists: Path, mode: str) -> None:
    """Switch the urban science options that are safe on the Kings College ancillaries."""
    if mode not in JULES_MODES:
        known = ", ".join(JULES_MODES)
        raise ValueError(f"unknown JULES mode {mode!r}; choose one of {known}")
    if mode == "urban_heat":
        return
    surface_path = namelists / "jules_surface.nml"
    urban_path = namelists / "urban.nml"
    surface = _replace_assignment(surface_path.read_text(), "l_anthrop_heat_src", ".false.", quoted=False)
    surface = _drop_assignment(surface, "anthrop_heat_option")
    surface = _drop_assignment(surface, "anthrop_heat_mean")
    urban = _replace_assignment(urban_path.read_text(), "anthrop_heat_scale", "0.00", quoted=False)
    if mode == "urban_simple":
        urban = _replace_assignment(urban, "l_urban_empirical", ".false.", quoted=False)
        for key in (
            "l_moruses_albedo",
            "l_moruses_emissivity",
            "l_moruses_macdonald",
            "l_moruses_rough",
            "l_moruses_storage",
            "l_moruses_storage_thin",
        ):
            urban = _replace_assignment(urban, key, ".false.", quoted=False)
    surface_path.write_text(surface)
    urban_path.write_text(urban)


URBAN_SURFACE_ORDER = ("wrr", "hwr", "hgt", "albwl", "albrd", "emisw", "emisr")
_SURFACE_ALIAS = {
    "canyon_hwr": "hwr",
    "ht_roof": "hgt",
    "alb_wall": "albwl",
    "alb_improad": "albrd",
    "em_wall": "emisw",
    "em_improad": "emisr",
}


def map_urban_surface(surface: dict) -> dict:
    """Translate CLMU-style or JULES urban keys into ``urban.nml`` const_val."""
    values: dict[str, float] = {}
    for key, value in (surface or {}).items():
        if value is None:
            continue
        name = str(key)
        if name == "wtlunit_roof":
            values["wrr"] = max(0.05, min(0.95, 1.0 - float(value)))
            continue
        name = _SURFACE_ALIAS.get(name, name)
        if name in URBAN_SURFACE_ORDER:
            values[name] = float(value)
    return values


def apply_urban_surface(namelists: Path, surface: dict) -> dict:
    """Write canyon geometry and albedo into ``urban.nml``.

    Supplying ``wrr``, ``hwr`` or ``hgt`` turns ``l_urban_empirical`` off so
    JULES uses these constants instead of inferring them from urban fraction.
    """
    mapped = map_urban_surface(surface)
    if not mapped:
        return {}
    path = namelists / "urban.nml"
    text = path.read_text()
    current = _urban_const_vals(text)
    current.update(mapped)
    rendered = ",".join(f"{current[key]:.6g}" for key in URBAN_SURFACE_ORDER)
    updated, count = re.subn(
        r"(?ms)(&urban_properties.*?const_val\s*=\s*)[^\n]+",
        rf"\g<1>{rendered}",
        text,
        count=1,
    )
    if count != 1:
        raise ValueError("urban.nml is missing const_val in &urban_properties")
    if any(key in mapped for key in ("wrr", "hwr", "hgt")):
        updated = _replace_assignment(updated, "l_urban_empirical", ".false.", quoted=False)
    path.write_text(updated)
    _sync_ancillary_urban(namelists / "ancillaries.nml", current)
    return current


def _urban_const_vals(text: str) -> dict[str, float]:
    match = re.search(r"(?ms)&urban_properties.*?const_val\s*=\s*([^\n]+)", text)
    if not match:
        raise ValueError("urban.nml is missing &urban_properties const_val")
    numbers = [float(item.strip()) for item in match.group(1).split(",") if item.strip()]
    if len(numbers) != len(URBAN_SURFACE_ORDER):
        raise ValueError("urban.nml const_val does not have 7 values")
    return dict(zip(URBAN_SURFACE_ORDER, numbers))


def _sync_ancillary_urban(path: Path, values: dict[str, float]) -> None:
    """JULES reads ``&urban_properties`` from ancillaries.nml, not urban.nml."""
    if not path.is_file():
        return
    rendered = ",".join(f"{values[key]:.6g}" for key in URBAN_SURFACE_ORDER)
    names = ",".join(f"'{key}'" for key in URBAN_SURFACE_ORDER)
    block = (
        "&urban_properties\n"
        "  nvars=7\n"
        "  use_file=7*.false.\n"
        f"  var={names}\n"
        f"  const_val={rendered}\n"
        "/\n"
    )
    text = path.read_text()
    updated, count = re.subn(r"(?ms)^&urban_properties\b.*?^/\s*\n", block, text, count=1)
    if count != 1:
        raise ValueError("ancillaries.nml is missing &urban_properties")
    path.write_text(updated)


def prepare_case(
    case_dir: Path,
    *,
    run_id: str,
    forcing: Path,
    data_start: str,
    data_end: str,
    run_start: str,
    run_end: str,
    mode: str = "urban_heat",
    surface: dict | None = None,
    exist_ok: bool = False,
) -> Path:
    """Create ``case_dir/namelists`` from the KCL default case.

    Ancillary and initial-state paths stay as they are in the template unless
    ``surface`` overrides canyon geometry. Existing namelists are kept when
    ``exist_ok`` is set, so a user can edit files under ``/case/namelists``.
    """
    namelists = case_dir / "namelists"
    fresh = not namelists.is_dir()
    if case_dir.exists() and not exist_ok:
        raise FileExistsError(f"case already exists: {case_dir}")
    if not TEMPLATE_NAMELISTS.is_dir():
        raise FileNotFoundError(f"template namelists missing: {TEMPLATE_NAMELISTS}")
    if not forcing.is_file():
        raise FileNotFoundError(f"forcing file missing: {forcing}")

    if fresh:
        case_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            TEMPLATE_NAMELISTS,
            namelists,
            ignore=shutil.ignore_patterns("*.bak", "*.bak2", "*~"),
        )
    (case_dir / "output").mkdir(parents=True, exist_ok=True)

    drive = (namelists / "drive.nml").read_text()
    drive = _replace_assignment(drive, "file", str(forcing.resolve()), quoted=True)
    drive = _replace_assignment(drive, "data_start", data_start, quoted=True)
    drive = _replace_assignment(drive, "data_end", data_end, quoted=True)
    (namelists / "drive.nml").write_text(drive)

    clock = (namelists / "timesteps.nml").read_text()
    clock = _replace_assignment(clock, "main_run_start", run_start, quoted=True)
    clock = _replace_assignment(clock, "main_run_end", run_end, quoted=True)
    (namelists / "timesteps.nml").write_text(clock)

    output = (namelists / "output.nml").read_text()
    output = _replace_assignment(output, "run_id", run_id, quoted=True)
    output = _replace_assignment(output, "output_dir", "output", quoted=True)
    (namelists / "output.nml").write_text(output)
    _retarget_paths(namelists)
    if fresh or mode != "urban_heat":
        apply_science_mode(namelists, mode)
    if surface:
        apply_urban_surface(namelists, surface)
    return namelists


def _retarget_paths(namelists: Path) -> None:
    replacement = str(JULES_ROOT)
    for path in namelists.glob("*.nml"):
        text = path.read_text()
        if _OLD_JULES in text:
            path.write_text(text.replace(_OLD_JULES, replacement))
