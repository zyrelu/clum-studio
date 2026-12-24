"""Single-column CLMU canyon explorer for CTSM ctsm5.4.069.

Radiation follows the CLMU technical note, section 2.16: canyon view factors,
direct-beam shadowing integrated over canyon orientation, diffuse exchange, and
radiosity for longwave. Surface temperatures use a bulk conduction and
resistance balance with the ctsm5.4.069 building controls
(urban_hac, urban_explicit_ac, building_temp_method, building_humidity_mode).
This is not a bit-for-bit substitute for the Fortran multi-layer soil, snow,
and building-energy integration.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path

SIGMA = 5.670374419e-8
RHO = 1.20
CP = 1004.0
LV = 2.45e6
P_PA = 101325.0
DT = 3600.0
AC_WASTEHEAT_FACTOR = 0.6
HT_WASTEHEAT_FACTOR = 0.2
WASTEHEAT_LIMIT = 100.0

ROOT = Path(__file__).resolve().parent
CTSM = Path(os.environ.get("CTSM_ROOT", ROOT.parent / "urban-climate-bridge" / "external" / "CTSM-release-clm5.0"))

PRESETS = {
    "MD": {
        "label": "Medium density",
        "canyon_hwr": 0.6,
        "wtlunit_roof": 0.40,
        "wtroad_perv": 0.45,
        "ht_roof": 8.0,
        "alb_roof": 0.30,
        "alb_wall": 0.25,
        "alb_improad": 0.12,
        "alb_perroad": 0.18,
    },
    "HD": {
        "label": "High density",
        "canyon_hwr": 1.6,
        "wtlunit_roof": 0.60,
        "wtroad_perv": 0.15,
        "ht_roof": 20.0,
        "alb_roof": 0.22,
        "alb_wall": 0.25,
        "alb_improad": 0.10,
        "alb_perroad": 0.18,
    },
    "TBD": {
        "label": "Tall building district",
        "canyon_hwr": 3.2,
        "wtlunit_roof": 0.72,
        "wtroad_perv": 0.05,
        "ht_roof": 45.0,
        "alb_roof": 0.18,
        "alb_wall": 0.28,
        "alb_improad": 0.08,
        "alb_perroad": 0.18,
    },
}

DEFAULTS = {
    "preset": "HD",
    "canyon_hwr": 1.6,
    "wtlunit_roof": 0.60,
    "wtroad_perv": 0.15,
    "ht_roof": 20.0,
    "alb_roof": 0.22,
    "alb_wall": 0.25,
    "alb_improad": 0.10,
    "alb_perroad": 0.18,
    "em_roof": 0.92,
    "em_wall": 0.90,
    "em_improad": 0.94,
    "em_perroad": 0.95,
    "tk_roof": 0.80,
    "tk_wall": 1.00,
    "tk_road": 1.20,
    "thick_roof": 0.15,
    "thick_wall": 0.20,
    "thick_road": 0.15,
    "cv": 2.0e6,
    "lat": 39.9,
    "doy": 196,
    "t_mean_c": 29.0,
    "t_amp_c": 6.0,
    "wind": 2.5,
    "rh": 0.55,
    "beta_perv": 0.35,
    "alb_rural": 0.20,
    "beta_rural": 0.55,
    "urban_hac": "ON_WASTEHEAT",
    "urban_explicit_ac": True,
    "ac_adoption": 0.70,
    "building_temp_method": 1,
    "building_humidity_mode": 0,
    "t_building_min_c": 18.0,
    "t_building_max_c": 24.0,
    "rh_building_max": 0.60,
    "q_internal": 2.0,
}


def version_info() -> dict:
    info = json.loads((ROOT / "VERSION.json").read_text())
    if (CTSM / ".git").exists():
        try:
            tag = subprocess.check_output(
                ["git", "-C", str(CTSM), "describe", "--tags"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            commit = subprocess.check_output(
                ["git", "-C", str(CTSM), "rev-parse", "HEAD"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            info["tag"] = tag
            info["commit"] = commit
            info["local_path"] = str(CTSM)
        except (OSError, subprocess.CalledProcessError):
            pass
    return info


def _clamp(value: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, value))


def qsat(temp_k: float) -> float:
    tc = temp_k - 273.15
    es = 611.2 * math.exp(17.67 * tc / (tc + 243.5))
    es = min(es, 0.6 * P_PA)
    return 0.622 * es / (P_PA - 0.378 * es)


def dqsat(temp_k: float) -> float:
    return (qsat(temp_k + 0.25) - qsat(temp_k - 0.25)) / 0.5


def view_factors(hwr: float) -> dict:
    r = max(float(hwr), 0.05)
    road_sky = math.sqrt(1.0 + r * r) - r
    road_wall = 0.5 * (1.0 - road_sky)
    wall_sky = 0.5 * (r + 1.0 - math.sqrt(1.0 + r * r)) / r
    wall_road = wall_sky
    wall_wall = 1.0 - wall_sky - wall_road
    return {
        "hwr": r,
        "road_sky": road_sky,
        "road_wall": road_wall,
        "wall_sky": wall_sky,
        "wall_road": wall_road,
        "wall_wall": wall_wall,
    }


def solar_hour(lat_deg: float, doy: int, hour: float) -> tuple[float, float, float]:
    decl = math.radians(23.45) * math.sin(2.0 * math.pi * (284 + doy) / 365.0)
    ha = math.radians(15.0 * (hour - 12.0))
    lat = math.radians(lat_deg)
    cosz = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(ha)
    if cosz <= 0.01:
        return math.pi / 2.0, 0.0, 0.0
    mu = math.acos(min(1.0, cosz))
    am = min(12.0, 1.0 / cosz)
    beam_trans = 0.72 ** am
    sw_dir = 1361.0 * beam_trans * cosz
    sw_dif = 0.30 * 1361.0 * cosz * (1.0 - beam_trans)
    return mu, sw_dir, sw_dif


def direct_incident(sw_dir: float, hwr: float, mu: float) -> tuple[float, float]:
    """Return (sunwall, road) direct-beam incident flux. Shaded wall is zero."""
    if sw_dir <= 0.0 or mu >= math.pi / 2.0 - 1e-4:
        return 0.0, 0.0
    tan_mu = math.tan(mu)
    if tan_mu < 1e-8:
        return 0.0, sw_dir
    arg = min(1.0, 1.0 / (hwr * tan_mu))
    theta0 = math.asin(max(0.0, arg))
    sunwall = 2.0 * sw_dir * (
        (1.0 / hwr) * (0.5 - theta0 / math.pi) + (1.0 / math.pi) * tan_mu * (1.0 - math.cos(theta0))
    )
    road = sw_dir * (
        2.0 * theta0 / math.pi - (2.0 / math.pi) * hwr * tan_mu * (1.0 - math.cos(theta0))
    )
    return max(0.0, sunwall), max(0.0, road)


def _bounce_solar(inc_road_extra: float, inc_sun: float, inc_shd: float, alb: dict, f_perv: float, vf: dict):
    hwr = vf["hwr"]
    abs_imp = 0.0
    abs_prv = 0.0
    abs_sun = 0.0
    abs_shd = 0.0
    sky = 0.0
    up_road_imp = inc_road_extra
    up_sun = inc_sun
    up_shd = inc_shd
    for _ in range(48):
        abs_imp += up_road_imp * (1.0 - alb["imp"])
        abs_prv += up_road_imp * (1.0 - alb["prv"])
        abs_sun += up_sun * (1.0 - alb["wall"])
        abs_shd += up_shd * (1.0 - alb["wall"])
        refl_imp = up_road_imp * alb["imp"]
        refl_prv = up_road_imp * alb["prv"]
        refl_sun = up_sun * alb["wall"]
        refl_shd = up_shd * alb["wall"]
        refl_road = refl_imp * (1.0 - f_perv) + refl_prv * f_perv
        sky += refl_road * vf["road_sky"] + hwr * (refl_sun * vf["wall_sky"] + refl_shd * vf["wall_sky"])
        to_road = hwr * (refl_sun * vf["wall_road"] + refl_shd * vf["wall_road"])
        to_sun = refl_road * vf["road_wall"] / hwr + refl_shd * vf["wall_wall"]
        to_shd = refl_road * vf["road_wall"] / hwr + refl_sun * vf["wall_wall"]
        if max(to_road, to_sun, to_shd) < 1e-4:
            break
        up_road_imp = to_road
        up_sun = to_sun
        up_shd = to_shd
    return abs_imp, abs_prv, abs_sun, abs_shd, sky


def absorb_solar(sw_dir: float, sw_dif: float, mu: float, vf: dict, alb: dict, f_perv: float) -> dict:
    hwr = vf["hwr"]
    sun_dir, road_dir = direct_incident(sw_dir, hwr, mu)
    road_dif = sw_dif * vf["road_sky"]
    wall_dif = sw_dif * vf["wall_sky"]
    abs_imp, abs_prv, abs_sun, abs_shd, sky = _bounce_solar(
        road_dir + road_dif, sun_dir + wall_dif, wall_dif, alb, f_perv, vf
    )
    roof_in = sw_dir + sw_dif
    return {
        "roof": roof_in * (1.0 - alb["roof"]),
        "imp": abs_imp,
        "prv": abs_prv,
        "sun": abs_sun,
        "shd": abs_shd,
        "road_incident": road_dir + road_dif,
        "sun_incident": sun_dir + wall_dif,
        "shd_incident": wall_dif,
        "roof_incident": roof_in,
        "canyon_sky_reflected": sky,
        "sw_dir": sw_dir,
        "sw_dif": sw_dif,
    }


def radiosity(temp: dict, em: dict, l_atm: float, vf: dict, f_perv: float) -> dict:
    """Incident longwave G and upward radiosity J on each canyon surface and the roof."""
    hwr = vf["hwr"]
    j_imp = em["imp"] * SIGMA * temp["imp"] ** 4
    j_prv = em["prv"] * SIGMA * temp["prv"] ** 4
    j_sun = em["wall"] * SIGMA * temp["sun"] ** 4
    j_shd = em["wall"] * SIGMA * temp["shd"] ** 4
    for _ in range(24):
        j_road = j_imp * (1.0 - f_perv) + j_prv * f_perv
        g_road = vf["road_sky"] * l_atm + vf["road_wall"] * (j_sun + j_shd)
        g_sun = vf["wall_sky"] * l_atm + (vf["road_wall"] / hwr) * j_road + vf["wall_wall"] * j_shd
        g_shd = vf["wall_sky"] * l_atm + (vf["road_wall"] / hwr) * j_road + vf["wall_wall"] * j_sun
        n_imp = em["imp"] * SIGMA * temp["imp"] ** 4 + (1.0 - em["imp"]) * g_road
        n_prv = em["prv"] * SIGMA * temp["prv"] ** 4 + (1.0 - em["prv"]) * g_road
        n_sun = em["wall"] * SIGMA * temp["sun"] ** 4 + (1.0 - em["wall"]) * g_sun
        n_shd = em["wall"] * SIGMA * temp["shd"] ** 4 + (1.0 - em["wall"]) * g_shd
        if max(abs(n_imp - j_imp), abs(n_prv - j_prv), abs(n_sun - j_sun), abs(n_shd - j_shd)) < 0.05:
            j_imp, j_prv, j_sun, j_shd = n_imp, n_prv, n_sun, n_shd
            break
        j_imp, j_prv, j_sun, j_shd = n_imp, n_prv, n_sun, n_shd
    j_roof = em["roof"] * SIGMA * temp["roof"] ** 4 + (1.0 - em["roof"]) * l_atm
    return {
        "g_imp": g_road,
        "g_prv": g_road,
        "g_sun": g_sun,
        "g_shd": g_shd,
        "g_roof": l_atm,
        "j_roof": j_roof,
    }


def solve_node(told, capacity, sabs, g_lw, em, r_ah, t_ref, resist, t_bound, beta, q_ref, tp) -> float:
    d_lw = 4.0 * SIGMA * max(tp, 200.0) ** 3
    k_h = RHO * CP / r_ah
    k_le = beta * RHO * LV / r_ah if beta > 0 else 0.0
    dq = dqsat(tp) if beta > 0 else 0.0
    qs = qsat(tp) if beta > 0 else 0.0
    cond = 1.0 / resist
    cap = capacity / DT
    lhs = cap + em * d_lw + k_h + cond + k_le * dq
    rhs = (
        cap * told
        + sabs
        + em * g_lw
        - em * (SIGMA * tp ** 4 - d_lw * tp)
        + k_h * t_ref
        + cond * t_bound
        - k_le * (qs - dq * tp - q_ref)
    )
    return rhs / lhs


def air_temperature(hour: float, t_mean_c: float, t_amp_c: float) -> float:
    return (t_mean_c + t_amp_c * math.cos(2.0 * math.pi * (hour - 15.0) / 24.0)) + 273.15


def longwave_down(temp_k: float, rh: float) -> float:
    # Clear-sky emissivity rises with humidity. Swinbank-like floor plus vapor term.
    e_atm = _clamp(0.62 + 0.28 * rh, 0.55, 0.90)
    return e_atm * SIGMA * temp_k ** 4


def normalize(raw: dict) -> dict:
    p = dict(DEFAULTS)
    p.update({k: raw[k] for k in raw if k in DEFAULTS or k in ("preset",)})
    p["canyon_hwr"] = _clamp(float(p["canyon_hwr"]), 0.1, 8.0)
    p["wtlunit_roof"] = _clamp(float(p["wtlunit_roof"]), 0.05, 0.9)
    p["wtroad_perv"] = _clamp(float(p["wtroad_perv"]), 0.0, 0.95)
    p["ht_roof"] = _clamp(float(p["ht_roof"]), 3.0, 120.0)
    for key in ("alb_roof", "alb_wall", "alb_improad", "alb_perroad", "alb_rural"):
        p[key] = _clamp(float(p[key]), 0.02, 0.9)
    for key in ("em_roof", "em_wall", "em_improad", "em_perroad"):
        p[key] = _clamp(float(p[key]), 0.5, 0.99)
    for key in ("tk_roof", "tk_wall", "tk_road"):
        p[key] = _clamp(float(p[key]), 0.05, 5.0)
    for key in ("thick_roof", "thick_wall", "thick_road"):
        p[key] = _clamp(float(p[key]), 0.02, 1.0)
    p["lat"] = _clamp(float(p["lat"]), -70.0, 70.0)
    p["doy"] = int(_clamp(float(p["doy"]), 1, 365))
    p["t_mean_c"] = _clamp(float(p["t_mean_c"]), -20.0, 45.0)
    p["t_amp_c"] = _clamp(float(p["t_amp_c"]), 0.0, 18.0)
    p["wind"] = _clamp(float(p["wind"]), 0.3, 15.0)
    p["rh"] = _clamp(float(p["rh"]), 0.05, 0.98)
    p["beta_perv"] = _clamp(float(p["beta_perv"]), 0.0, 1.0)
    p["beta_rural"] = _clamp(float(p["beta_rural"]), 0.0, 1.0)
    p["ac_adoption"] = _clamp(float(p["ac_adoption"]), 0.0, 1.0)
    p["building_temp_method"] = 1 if int(p["building_temp_method"]) == 1 else 0
    p["building_humidity_mode"] = int(_clamp(float(p["building_humidity_mode"]), 0, 2))
    p["t_building_min_c"] = _clamp(float(p["t_building_min_c"]), 10.0, 28.0)
    p["t_building_max_c"] = _clamp(float(p["t_building_max_c"]), p["t_building_min_c"] + 0.5, 35.0)
    p["rh_building_max"] = _clamp(float(p["rh_building_max"]), 0.3, 0.9)
    p["q_internal"] = _clamp(float(p["q_internal"]), 0.0, 40.0)
    hac = str(p["urban_hac"])
    p["urban_hac"] = hac if hac in ("OFF", "ON", "ON_WASTEHEAT") else "ON_WASTEHEAT"
    p["urban_explicit_ac"] = bool(p["urban_explicit_ac"])
    if p["building_humidity_mode"] > 0 and p["building_temp_method"] != 1:
        p["building_humidity_mode"] = 0
    if p["building_humidity_mode"] == 2 and p["urban_hac"] == "OFF":
        p["building_humidity_mode"] = 1
    if p["building_humidity_mode"] == 2 and not p["urban_explicit_ac"]:
        p["building_humidity_mode"] = 1
    return p


def resistances(wind: float, hwr: float) -> dict:
    u = max(wind, 0.3)
    u_can = u / (1.0 + 0.35 * hwr)
    return {
        "roof": 1.0 / (0.012 * u),
        "wall": 1.0 / (0.010 * max(u_can, 0.3)),
        "road": 1.0 / (0.008 * max(u_can, 0.25)),
        "top": 1.0 / (0.015 * u),
        "rural": 1.0 / (0.012 * u),
    }


def canyon_air(ts, ra, f_perv, hwr, f_roof, t_air, q_anthro) -> float:
    k_road = RHO * CP / ra["road"]
    k_wall = RHO * CP / ra["wall"]
    k_top = RHO * CP / ra["top"]
    # Balance per urban square metre.
    road_frac = 1.0 - f_roof
    a_sum = road_frac * k_road + road_frac * hwr * 2.0 * k_wall + road_frac * k_top
    b_sum = (
        road_frac * k_road * ((1.0 - f_perv) * ts["imp"] + f_perv * ts["prv"])
        + road_frac * hwr * k_wall * (ts["sun"] + ts["shd"])
        + road_frac * k_top * t_air
        + q_anthro
    )
    return b_sum / a_sum


def step_hour(state: dict, hour: float, p: dict, weather: dict | None = None) -> dict:
    vf = view_factors(p["canyon_hwr"])
    hwr = vf["hwr"]
    f_roof = p["wtlunit_roof"]
    f_perv = p["wtroad_perv"]
    t_air = air_temperature(hour, p["t_mean_c"], p["t_amp_c"])
    mu, sw_dir, sw_dif = solar_hour(p["lat"], p["doy"], hour)
    rh = p["rh"]
    wind = p["wind"]
    l_atm = longwave_down(t_air, rh)
    if weather:
        t_air = float(weather["tair_c"]) + 273.15
        rh = float(weather.get("rh", rh))
        wind = float(weather.get("wind", wind))
        if weather.get("sw_dir") is not None:
            sw_dir = max(0.0, float(weather["sw_dir"]))
            sw_dif = max(0.0, float(weather.get("sw_dif") or 0.0))
        else:
            sw = max(0.0, float(weather["sw_down"]))
            sw_dir = 0.8 * sw
            sw_dif = 0.2 * sw
        if weather.get("zenith_deg") is not None:
            mu = math.radians(float(weather["zenith_deg"]))
        else:
            mu = math.radians(45.0) if sw_dir + sw_dif > 0.0 else math.pi / 2.0
        l_atm = float(weather["lw_down"]) if weather.get("lw_down") is not None else longwave_down(t_air, rh)
        hour = float(weather.get("hour", hour))
    q_air = rh * qsat(t_air)
    alb = {
        "roof": p["alb_roof"],
        "wall": p["alb_wall"],
        "imp": p["alb_improad"],
        "prv": p["alb_perroad"],
    }
    em = {
        "roof": p["em_roof"],
        "wall": p["em_wall"],
        "imp": p["em_improad"],
        "prv": p["em_perroad"],
    }
    solar = absorb_solar(sw_dir, sw_dif, mu, vf, alb, f_perv)
    ra = resistances(wind, hwr)
    cv = float(p.get("cv", DEFAULTS["cv"]))
    cap = {
        "roof": cv * p["thick_roof"],
        "wall": cv * p["thick_wall"],
        "road": cv * p["thick_road"],
        "building": 1.2e5,
        "rural": cv * 0.10,
    }
    resist = {
        "roof": p["thick_roof"] / p["tk_roof"],
        "wall": p["thick_wall"] / p["tk_wall"],
        "road": p["thick_road"] / p["tk_road"],
        "rural": 0.10 / 0.8,
    }
    tmin = p["t_building_min_c"] + 273.15
    tmax = p["t_building_max_c"] + 273.15
    adoption = p["ac_adoption"] if p["urban_explicit_ac"] else 1.0
    hac_on = p["urban_hac"] in ("ON", "ON_WASTEHEAT")
    t_deep = p["t_mean_c"] + 273.15
    told = dict(state)
    ts = dict(state)
    q_ac = 0.0
    q_heat = 0.0
    q_dehum = 0.0
    waste = 0.0
    heat_from_ac = 0.0
    for _ in range(10):
        lw = radiosity(ts, em, l_atm, vf, f_perv)
        tc = ts["canyon"]
        tb = ts["building"]
        nxt = {
            "roof": solve_node(told["roof"], cap["roof"], solar["roof"], lw["g_roof"], em["roof"], ra["roof"], t_air, resist["roof"], tb, 0.0, q_air, ts["roof"]),
            "sun": solve_node(told["sun"], cap["wall"], solar["sun"], lw["g_sun"], em["wall"], ra["wall"], tc, resist["wall"], tb, 0.0, q_air, ts["sun"]),
            "shd": solve_node(told["shd"], cap["wall"], solar["shd"], lw["g_shd"], em["wall"], ra["wall"], tc, resist["wall"], tb, 0.0, q_air, ts["shd"]),
            "imp": solve_node(told["imp"], cap["road"], solar["imp"], lw["g_imp"], em["imp"], ra["road"], tc, resist["road"], t_deep, 0.0, q_air, ts["imp"]),
            "prv": solve_node(told["prv"], cap["road"], solar["prv"], lw["g_prv"], em["prv"], ra["road"], tc, resist["road"], t_deep, p["beta_perv"], q_air, ts["prv"]),
            "rural": solve_node(
                told["rural"], cap["rural"], (sw_dir + sw_dif) * (1.0 - p["alb_rural"]), l_atm, 0.96,
                ra["rural"], t_air, resist["rural"], t_deep, p["beta_rural"], q_air, ts["rural"],
            ),
        }
        q_into = (
            f_roof * (nxt["roof"] - tb) / resist["roof"]
            + (1.0 - f_roof) * hwr * ((nxt["sun"] - tb) / resist["wall"] + (nxt["shd"] - tb) / resist["wall"])
        )
        free = told["building"] + (DT / cap["building"]) * (q_into + p["q_internal"])
        q_ac = 0.0
        q_heat = 0.0
        tb_new = free
        if hac_on and p["building_temp_method"] == 1:
            if free > tmax:
                tb_new = tmax
                q_ac = (cap["building"] / DT) * (free - tmax) * adoption
            elif free < tmin:
                tb_new = tmin
                q_heat = (cap["building"] / DT) * (tmin - free) * adoption
        elif hac_on and p["building_temp_method"] == 0:
            tb_new = _clamp(free, tmin, tmax)
            if free > tmax:
                q_ac = (cap["building"] / DT) * (free - tmax) * adoption
            elif free < tmin:
                q_heat = (cap["building"] / DT) * (tmin - free) * adoption
        q_dehum = 0.0
        if p["building_humidity_mode"] == 2 and hac_on:
            q_set = p["rh_building_max"] * qsat(tmax)
            # 0.5 air changes per hour over a 3 m floor height.
            vent = RHO * 0.5 * 3.0 / 3600.0
            extra = vent * LV * max(0.0, q_air - q_set) * adoption
            q_dehum = extra
            q_ac += extra
        heat_from_ac = q_ac if hac_on else 0.0
        waste = 0.0
        if p["urban_hac"] == "ON_WASTEHEAT":
            waste = min(WASTEHEAT_LIMIT, AC_WASTEHEAT_FACTOR * q_ac + HT_WASTEHEAT_FACTOR * q_heat)
        anthro = heat_from_ac + waste
        tc_new = canyon_air(nxt, ra, f_perv, hwr, f_roof, t_air, anthro)
        nxt["building"] = tb_new
        nxt["canyon"] = tc_new
        nxt["rural"] = nxt["rural"]
        delta = max(abs(nxt[k] - ts[k]) for k in ("roof", "sun", "shd", "imp", "prv", "building", "canyon", "rural"))
        ts = nxt
        if delta < 0.02:
            break
    k_road = RHO * CP / ra["road"]
    k_wall = RHO * CP / ra["wall"]
    k_roof = RHO * CP / ra["roof"]
    qh_roof = k_roof * (ts["roof"] - t_air)
    qh_road = k_road * ((1.0 - f_perv) * (ts["imp"] - ts["canyon"]) + f_perv * (ts["prv"] - ts["canyon"]))
    qh_wall = k_wall * ((ts["sun"] - ts["canyon"]) + (ts["shd"] - ts["canyon"]))
    qh_urban = f_roof * qh_roof + (1.0 - f_roof) * (qh_road + hwr * qh_wall)
    qe_prv = p["beta_perv"] * RHO * LV / ra["road"] * (qsat(ts["prv"]) - q_air)
    qe_urban = (1.0 - f_roof) * f_perv * qe_prv
    qe_rural = p["beta_rural"] * RHO * LV / ra["rural"] * (qsat(ts["rural"]) - q_air)
    qh_rural = RHO * CP / ra["rural"] * (ts["rural"] - t_air)
    return {
        "state": ts,
        "hour": hour,
        "t_air_c": t_air - 273.15,
        "t_canyon_c": ts["canyon"] - 273.15,
        "t_roof_c": ts["roof"] - 273.15,
        "t_sunwall_c": ts["sun"] - 273.15,
        "t_shdwall_c": ts["shd"] - 273.15,
        "t_improad_c": ts["imp"] - 273.15,
        "t_perroad_c": ts["prv"] - 273.15,
        "t_building_c": ts["building"] - 273.15,
        "t_rural_c": ts["rural"] - 273.15,
        "uhi_canyon_c": ts["canyon"] - t_air,
        "uhi_road_c": ts["imp"] - ts["rural"],
        "sw_down": sw_dir + sw_dif,
        "sw_dir": sw_dir,
        "sw_dif": sw_dif,
        "zenith_deg": math.degrees(mu),
        "abs_roof": solar["roof"],
        "abs_road": (1.0 - f_perv) * solar["imp"] + f_perv * solar["prv"],
        "abs_sunwall": solar["sun"],
        "abs_shdwall": solar["shd"],
        "qh": qh_urban,
        "qe": qe_urban,
        "qh_rural": qh_rural,
        "qe_rural": qe_rural,
        "q_ac": q_ac,
        "q_heat": q_heat,
        "q_dehum": q_dehum,
        "wasteheat": waste,
        "heat_from_ac": heat_from_ac,
        "view": vf,
    }


def initial_state(p: dict) -> dict:
    t0 = p["t_mean_c"] + 273.15
    return {
        "roof": t0,
        "sun": t0,
        "shd": t0,
        "imp": t0,
        "prv": t0,
        "building": p["t_building_max_c"] + 273.15,
        "canyon": t0,
        "rural": t0,
    }


def namelist_text(p: dict) -> str:
    logical = ".true." if p["urban_explicit_ac"] else ".false."
    return (
        "! clmu_inparm for CTSM ctsm5.4.069 / clm6_0\n"
        "&clmu_inparm\n"
        f"  urban_hac = '{p['urban_hac']}'\n"
        f"  urban_explicit_ac = {logical}\n"
        f"  building_temp_method = {int(p['building_temp_method'])}\n"
        f"  building_humidity_mode = {int(p['building_humidity_mode'])}\n"
        "/\n"
    )


def surface_card(p: dict) -> str:
    return "\n".join(
        [
            "CANYON_HWR   {:.3f}".format(p["canyon_hwr"]),
            "HT_ROOF      {:.2f} m".format(p["ht_roof"]),
            "WTLUNIT_ROOF {:.3f}".format(p["wtlunit_roof"]),
            "WTROAD_PERV  {:.3f}".format(p["wtroad_perv"]),
            "ALB_ROOF     {:.3f}".format(p["alb_roof"]),
            "ALB_WALL     {:.3f}".format(p["alb_wall"]),
            "ALB_IMPROAD  {:.3f}".format(p["alb_improad"]),
            "ALB_PERROAD  {:.3f}".format(p["alb_perroad"]),
            "EM_ROOF      {:.3f}".format(p["em_roof"]),
            "EM_WALL      {:.3f}".format(p["em_wall"]),
            "EM_IMPROAD   {:.3f}".format(p["em_improad"]),
            "EM_PERROAD   {:.3f}".format(p["em_perroad"]),
            "T_BUILDING_MIN {:.2f} C".format(p["t_building_min_c"]),
            "T_BUILDING_MAX {:.2f} C".format(p["t_building_max_c"]),
        ]
    )


def _public_row(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in ("state", "view")}


_MAX_SPINUP_DAYS = 365 * 30


def clamp_spinup_days(value, default: int = 3) -> int:
    if value is None or value == "":
        return default
    try:
        days = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(days, _MAX_SPINUP_DAYS))


def spinup_cycle(rows: list, days: int) -> list:
    """Cycle climatology (a day, a period, or a year) until `days` of hours are filled."""
    days = clamp_spinup_days(days, 0)
    if days <= 0 or not rows:
        return []
    need = days * 24
    cycle = list(rows)
    repeats = (need + len(cycle) - 1) // len(cycle)
    return (cycle * repeats)[:need]


def spinup_rmse(prev: list[float], last: list[float]) -> float | None:
    if not prev or not last or len(prev) != len(last):
        return None
    mean = sum((a - b) ** 2 for a, b in zip(prev, last)) / len(last)
    return round(mean ** 0.5, 3)


def simulate(raw: dict) -> dict:
    p = normalize(raw or {})
    forcing = (raw or {}).get("forcing") if isinstance(raw, dict) else None
    spinup_days = (raw or {}).get("spinup_days") if isinstance(raw, dict) else None
    state = initial_state(p)
    series = []
    spin_meta = {"spinup_days": 0, "spinup_hours": 0, "spinup_rmse_c": None}
    if forcing:
        rows = list(forcing)
        if not rows:
            raise ValueError("forcing series is empty")
        days = 1 if spinup_days is None else clamp_spinup_days(spinup_days, 1)
        warmup = spinup_cycle(rows, days)
        cycle_len = len(rows) if rows else 0
        prev_cycle: list[float] = []
        last_cycle: list[float] = []
        for index, weather in enumerate(warmup):
            if not isinstance(weather, dict):
                raise ValueError("each forcing row must be an object")
            spun = step_hour(state, float(weather.get("hour", index % 24)), p, weather)
            state = spun["state"]
            if cycle_len and days >= 2 and len(warmup) - 2 * cycle_len <= index < len(warmup) - cycle_len:
                prev_cycle.append(spun["t_canyon_c"])
            if cycle_len and index >= len(warmup) - cycle_len:
                last_cycle.append(spun["t_canyon_c"])
        spin_meta = {
            "spinup_days": int(days or 0),
            "spinup_hours": len(warmup),
            "spinup_rmse_c": spinup_rmse(prev_cycle, last_cycle),
        }
        for index, weather in enumerate(rows):
            if not isinstance(weather, dict):
                raise ValueError("each forcing row must be an object")
            spun = step_hour(state, float(weather.get("hour", index % 24)), p, weather)
            state = spun["state"]
            series.append(spun)
        kept = series
    else:
        days = 1 if spinup_days is None else clamp_spinup_days(spinup_days, 1)
        for hour in list(range(24)) * max(1, min(int(days or 0), 14) + 1):
            spun = step_hour(state, float(hour), p)
            state = spun["state"]
            series.append(spun)
        kept = series[-24:]
        spin_meta = {"spinup_days": int(days or 0), "spinup_hours": max(0, len(series) - 24), "spinup_rmse_c": None}
    hours = [_public_row(row) for row in kept]
    noon = min(hours, key=lambda item: abs(float(item["hour"]) - 12.0))
    return {
        "params": p,
        "view": view_factors(p["canyon_hwr"]),
        "hours": hours,
        "noon": noon,
        "namelist": namelist_text(p),
        "surface": surface_card(p),
        "version": version_info(),
        "forcing_rows": len(hours),
        "spinup_days": spin_meta["spinup_days"],
        "spinup_hours": spin_meta["spinup_hours"],
        "spinup_rmse_c": spin_meta["spinup_rmse_c"],
        "note": (
            "Canyon view factors, direct-beam shading and longwave radiosity follow CLMU technical note 2.16. "
            "Air-conditioning waste-heat factors 0.6 and 0.2, and the 100 W m-2 cap, come from ctsm5.4.069 clm_varcon. "
            "Wall and road temperatures are a single-layer diagnostic, not the Fortran multi-layer soil and building model."
        ),
    }


def radiation_closure(hwr: float, mu_deg: float, sw_dir: float, sw_dif: float, f_roof: float = 0.5) -> dict:
    vf = view_factors(hwr)
    sun, road = direct_incident(sw_dir, vf["hwr"], math.radians(mu_deg))
    direct_out = f_roof * sw_dir + (1.0 - f_roof) * (road + vf["hwr"] * sun)
    diffuse_road = sw_dif * vf["road_sky"]
    diffuse_wall = sw_dif * vf["wall_sky"]
    diffuse_out = f_roof * sw_dif + (1.0 - f_roof) * (diffuse_road + vf["hwr"] * (diffuse_wall + diffuse_wall))
    alb = {"roof": 0.2, "wall": 0.3, "imp": 0.1, "prv": 0.15}
    absorbed = absorb_solar(sw_dir, sw_dif, math.radians(mu_deg), vf, alb, 0.2)
    incident_ground = absorbed["road_incident"] + vf["hwr"] * (absorbed["sun_incident"] + absorbed["shd_incident"])
    absorbed_ground = (
        (1 - 0.2) * absorbed["imp"] + 0.2 * absorbed["prv"]
        + vf["hwr"] * (absorbed["sun"] + absorbed["shd"])
    )
    return {
        "direct_error": direct_out - sw_dir,
        "diffuse_error": diffuse_out - sw_dif,
        "trap_error": incident_ground - absorbed_ground - absorbed["canyon_sky_reflected"],
        "wall_sum": vf["wall_sky"] + vf["wall_road"] + vf["wall_wall"],
        "road_sum": vf["road_sky"] + 2 * vf["road_wall"],
    }
