import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "jules_app"))

from clmu_column import radiation_closure, simulate, spinup_cycle, view_factors
from datasets import parse_csv_text
from datetime import datetime, timedelta

from library import load_forcing, save_forcing
from scales import period_windows, run_globe
from api_keys import KeyRequired, require_key
from weather import rows_from_visualcrossing
from usurf import lookup as lookup_usurf
from intent import english_reply
from workflow import StudioCrew, execute_plan
from workbench import forcing_series, present_surface_set
from jules_app.namelist import apply_urban_surface, prepare_case
from jules_app.settings import DEFAULT_FORCING


class RadiationTests(unittest.TestCase):
    def test_view_factors_sum_to_one(self):
        for hwr in (0.1, 0.5, 1.0, 2.5, 6.0):
            vf = view_factors(hwr)
            self.assertAlmostEqual(vf["wall_sky"] + vf["wall_road"] + vf["wall_wall"], 1.0, places=9)
            self.assertAlmostEqual(vf["road_sky"] + 2 * vf["road_wall"], 1.0, places=9)

    def test_beam_and_diffuse_conserve(self):
        for hwr in (0.2, 1.0, 3.0):
            for mu in (0, 25, 55, 80):
                closure = radiation_closure(hwr, mu, 500.0, 120.0)
                self.assertAlmostEqual(closure["direct_error"], 0.0, places=6)
                self.assertAlmostEqual(closure["diffuse_error"], 0.0, places=6)
                self.assertAlmostEqual(closure["trap_error"], 0.0, places=3)

    def test_deeper_canyon_shades_the_road(self):
        wide = simulate({"preset": "MD", "canyon_hwr": 0.3, "urban_hac": "OFF"})
        deep = simulate({"preset": "TBD", "canyon_hwr": 4.0, "urban_hac": "OFF"})
        self.assertLess(deep["noon"]["abs_road"], wide["noon"]["abs_road"])


class BuildingTests(unittest.TestCase):
    def test_wasteheat_raises_canyon_air(self):
        off = simulate({"urban_hac": "OFF", "building_humidity_mode": 0})
        waste = simulate({"urban_hac": "ON_WASTEHEAT", "building_humidity_mode": 0, "urban_explicit_ac": True})
        self.assertGreater(waste["noon"]["t_canyon_c"], off["noon"]["t_canyon_c"])
        self.assertGreater(waste["noon"]["wasteheat"], 0.0)
        self.assertEqual(off["noon"]["wasteheat"], 0.0)

    def test_humidity_mode_adds_dehumidification_only_when_enabled(self):
        dry = simulate({"building_humidity_mode": 0, "urban_hac": "ON_WASTEHEAT", "urban_explicit_ac": True})
        wet = simulate({
            "building_humidity_mode": 2,
            "urban_hac": "ON_WASTEHEAT",
            "urban_explicit_ac": True,
            "building_temp_method": 1,
            "rh": 0.85,
        })
        self.assertEqual(dry["noon"]["q_dehum"], 0.0)
        self.assertGreater(wet["noon"]["q_dehum"], 0.0)

    def test_uploaded_hourly_weather_replaces_the_clear_sky_day(self):
        out = simulate({"forcing": [{"hour": 15, "tair_c": 10.0, "sw_down": 0.0, "wind": 3.0, "rh": 0.4}]})
        self.assertEqual(out["forcing_rows"], 1)
        self.assertAlmostEqual(out["hours"][0]["t_air_c"], 10.0, places=3)
        self.assertEqual(out["hours"][0]["sw_down"], 0.0)

    def test_day_is_finite_and_ordered(self):
        out = simulate({})
        self.assertEqual(len(out["hours"]), 24)
        self.assertIn("ctsm5.4.069", out["version"]["tag"])
        self.assertIn("urban_hac", out["namelist"])
        for row in out["hours"]:
            for key in ("t_canyon_c", "t_roof_c", "t_improad_c", "t_building_c"):
                self.assertTrue(math.isfinite(row[key]))
                self.assertGreater(row[key], -40.0)
                self.assertLess(row[key], 80.0)


class DatasetModeTests(unittest.TestCase):
    def test_csv_requires_temperature_and_shortwave(self):
        rows = parse_csv_text("hour,tair_c,sw_down,rh\n3,21.5,120,70\n")
        self.assertEqual(rows[0]["hour"], 3.0)
        self.assertEqual(rows[0]["rh"], 0.7)
        with self.assertRaises(ValueError):
            parse_csv_text("hour,temperature\n1,20\n")

    def test_jules_simple_mode_turns_moruses_off(self):
        parent = Path(tempfile.mkdtemp(prefix="jules-mode-"))
        case = parent / "case"
        try:
            prepare_case(
                case,
                run_id="mode-check",
                forcing=DEFAULT_FORCING,
                data_start="2011-03-01 00:00:00",
                data_end="2014-02-01 00:00:00",
                run_start="2012-04-01 00:00:00",
                run_end="2012-04-02 00:00:00",
                mode="urban_simple",
            )
            urban = (case / "namelists" / "urban.nml").read_text()
            surface = (case / "namelists" / "jules_surface.nml").read_text()
            self.assertIn("l_moruses_albedo=.false.", urban)
            self.assertIn("l_urban_empirical=.false.", urban)
            self.assertIn("anthrop_heat_scale=0.00", urban)
            self.assertIn("l_anthrop_heat_src=.false.", surface)
            self.assertNotIn("anthrop_heat_option", surface)
        finally:
            shutil.rmtree(parent)

    def test_fabric_mode_overrides_heat_without_editing_geometry(self):
        shown = present_surface_set("kcl-urban", "urban_fabric")
        fields = {field["key"]: field for group in shown["groups"] for field in group["fields"]}
        self.assertEqual(fields["anthrop_heat_scale"]["value"], 0.0)
        self.assertTrue(fields["anthrop_heat_scale"]["overridden"])
        self.assertEqual(fields["hwr"]["value"], 1.13)
        self.assertNotIn("overridden", fields["hwr"])

    def test_forcing_window_is_celsius_and_hourly(self):
        overview = forcing_series("kcl-era5", max_points=100)
        self.assertEqual(overview["suggested"]["start"], "2012-04-01 00:00:00")
        self.assertLess(overview["series"]["tair_c"][0], 80)
        window = forcing_series("kcl-era5", start="2012-04-01 00:00:00", end="2012-04-08 00:00:00", max_points=400)
        self.assertGreaterEqual(window["n_times"], 24 * 7)
        self.assertEqual(window["missing"], [])
        self.assertLess(window["series"]["precip_mm_h"][0], 50)


class GlobeColumnTests(unittest.TestCase):
    def test_archive_forcing_drives_canyon_air_and_exposes_surface(self):
        rows = []
        for hour in range(24):
            rows.append({
                "time": f"2024-07-01T{hour:02d}:00",
                "tair_c": 11.0 + hour * 0.2,
                "sw_down": 0.0 if hour < 6 or hour > 18 else 400.0,
                "rh": 0.4,
                "wind": 3.0,
                "precip_mm": 0.0,
            })
        out = run_globe({
            "scale": "point",
            "preset": "HD",
            "start": "2024-07-01",
            "end": "2024-07-01",
            "weather": "archive",
            "place": {"name": "Test City", "lat": 39.9, "lon": 116.4},
            "series": [{"name": "Test City", "rows": rows}],
        })
        self.assertEqual(out["engine"], "clmu")
        self.assertEqual(out["weather"], "archive")
        self.assertTrue(out["checks"]["air_follows_forcing"])
        self.assertAlmostEqual(out["members"][0]["hours"][0]["t_air_c"], 11.0, places=2)
        self.assertAlmostEqual(out["members"][0]["hours"][5]["t_air_c"], 12.0, places=2)
        surface = out["surface"]
        self.assertEqual(surface["preset"], "USURF")
        self.assertGreater(surface["ht_roof"], 8.0)
        self.assertIn("u-surf", surface["kind"].lower())

    def test_clmu_always_uses_usurf(self):
        payload = {
            "scale": "district",
            "preset": "HD",
            "start": "2024-07-01",
            "end": "2024-07-01",
            "place": {"name": "Test City", "lat": 39.9, "lon": 116.4},
        }
        out = run_globe(payload)
        self.assertEqual(out["surface_mode"], "usurf")
        self.assertEqual(len(out["members"]), 1)
        self.assertEqual(out["members"][0]["preset"], "USURF")
        self.assertEqual(out["weather"], "clear-sky")
        self.assertTrue(out["checks"]["air_follows_forcing"])

    def test_usurf_gives_different_cities_different_morphology(self):
        london = lookup_usurf(51.5118, -0.1167, "London")
        beijing = lookup_usurf(39.90, 116.41, "Beijing")
        tokyo = lookup_usurf(35.68, 139.69, "Tokyo")
        self.assertAlmostEqual(london["ht_roof"], 27.45, places=1)
        self.assertNotAlmostEqual(beijing["ht_roof"], tokyo["ht_roof"], places=1)
        self.assertNotAlmostEqual(beijing["canyon_hwr"], tokyo["canyon_hwr"], places=2)

    def test_spinup_changes_fabric_temperature_but_air_follows_forcing(self):
        payload = {
            "scale": "point",
            "start": "2024-07-01",
            "end": "2024-07-01",
            "place": {"name": "Beijing", "lat": 39.90, "lon": 116.41},
        }
        cold = run_globe({**payload, "spinup_days": 0})
        warm = run_globe({**payload, "spinup_days": 3})
        self.assertEqual(cold["spinup_hours"], 0)
        self.assertEqual(warm["spinup_hours"], 72)
        self.assertEqual(cold["members"][0]["hours"][0]["t_air_c"], warm["members"][0]["hours"][0]["t_air_c"])
        self.assertNotAlmostEqual(
            cold["members"][0]["hours"][0]["t_roof_c"],
            warm["members"][0]["hours"][0]["t_roof_c"],
            places=2,
        )
        self.assertIsNotNone(warm["spinup_rmse_c"])

    def test_spinup_cycle_can_cover_decades(self):
        day = [{"hour": h, "tair_c": 20.0} for h in range(24)]
        decade = spinup_cycle(day * 365, 3650)
        self.assertEqual(len(decade), 3650 * 24)
        self.assertEqual(decade[0]["hour"], 0)
        self.assertEqual(decade[24]["hour"], 0)

    def test_globe_usurf_point_reads_the_city_cell(self):
        out = run_globe({
            "scale": "point",
            "preset": "USURF",
            "start": "2024-07-01",
            "end": "2024-07-01",
            "place": {"name": "Beijing", "lat": 39.90, "lon": 116.41},
        })
        self.assertEqual(out["surface_mode"], "usurf")
        self.assertEqual(out["surface"]["preset"], "USURF")
        self.assertGreater(out["surface"]["ht_roof"], 8.0)
        self.assertLess(out["surface"]["ht_roof"], 40.0)

    def test_forcing_library_roundtrip(self):
        rows = [{"time": "2024-07-01T00:00", "tair_c": 20.0, "rh": 0.5, "wind": 2.0, "sw_down": 10, "sw_dir": 8, "sw_dif": 2, "precip_mm": 0}]
        saved = save_forcing(12.3456, 98.7654, "2024-07-01", "2024-07-01", rows, "test", name="CachePlace")
        loaded = load_forcing(12.3456, 98.7654, "2024-07-01", "2024-07-01")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["rows"][0]["tair_c"], 20.0)
        self.assertTrue(saved["path"].endswith(".json"))

    def test_cds_forcing_refuses_without_a_key(self):
        with self.assertRaises(KeyRequired):
            require_key("cds-era5")

    def test_visualcrossing_forcing_refuses_without_a_key(self):
        with self.assertRaises(KeyRequired):
            require_key("visualcrossing")

    def test_visualcrossing_parser_builds_hourly_rows(self):
        rows = rows_from_visualcrossing({
            "days": [{
                "datetime": "2024-07-01",
                "hours": [
                    {"datetime": "00:00:00", "temp": 24.0, "humidity": 60, "windspeed": 18.0, "solarradiation": 0, "precip": 0},
                    {"datetime": "12:00:00", "temp": 31.5, "humidity": 40, "windspeed": 10.8, "solarradiation": 700, "precip": 1.2},
                ],
            }]
        })
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["time"], "2024-07-01T00:00")
        self.assertAlmostEqual(rows[0]["tair_c"], 24.0)
        self.assertAlmostEqual(rows[0]["rh"], 0.6)
        self.assertAlmostEqual(rows[0]["wind"], 5.0, places=2)
        self.assertAlmostEqual(rows[1]["sw_down"], 700.0)
        self.assertAlmostEqual(rows[1]["precip_mm"], 1.2)

    def test_english_reply_strips_chinese(self):
        out = english_reply(
            "ERA5 数据已下载（北京）。",
            {"action": "run", "place": "Beijing", "start": "2024-07-01", "end": "2024-07-31", "forcing": "open-meteo"},
        )
        self.assertNotRegex(out, r"[\u4e00-\u9fff]")
        self.assertIn("Beijing", out)
        self.assertEqual(english_reply("Downloaded ERA5 for Beijing."), "Downloaded ERA5 for Beijing.")

    def test_camel_crew_tools_search_and_surface(self):
        crew = StudioCrew({"text": "Beijing", "start": "2024-07-01", "end": "2024-07-01"})
        hit = crew.search_place("Beijing")
        self.assertTrue(hit["ok"])
        self.assertAlmostEqual(hit["match"]["lat"], 39.90, places=1)
        surface = crew.lookup_surface(39.90, 116.41, "Beijing")
        self.assertTrue(surface["ok"])
        self.assertGreater(surface["ht_roof"], 8.0)
        packed = crew.pack("Beijing")
        self.assertEqual(packed["framework"], "camel")
        self.assertEqual(packed["steps"][0]["agent"], "planner")
        self.assertEqual(packed["steps"][1]["agent"], "surveyor")

    def test_workflow_falls_back_when_camel_raises(self):
        from workflow import run_workflow
        from unittest.mock import patch

        with patch("workflow._camel_plan", side_effect=RuntimeError("no model")):
            with patch("intent._ask_model", side_effect=RuntimeError("no model")):
                out = run_workflow({"text": "What is CLMU?"})
        self.assertEqual(out["framework"], "rules")
        self.assertEqual(out["action"], "explain")

    def test_rules_keep_multi_year_era5_span(self):
        from intent import _normalize, _rules

        raw = _rules("download era5 for beijing from 2024 to 2025 and run clmu", {})
        out = _normalize(raw, "download era5 for beijing from 2024 to 2025 and run clmu", "rules")
        self.assertEqual(out["action"], "run")
        self.assertEqual(out["weather"], "archive")
        self.assertEqual(out["forcing"], "open-meteo")
        self.assertEqual(out["start"], "2024-01-01")
        self.assertEqual(out["end"], "2025-12-31")
        label = (out["place"] or {}).get("label") or (out["place"] or {}).get("name")
        self.assertIn("Beijing", str(label))

    def test_period_windows_cover_two_years(self):
        windows = period_windows(datetime(2024, 1, 1), datetime(2025, 12, 31), 31)
        self.assertGreaterEqual(len(windows), 24)
        self.assertEqual(windows[0][0], datetime(2024, 1, 1))
        self.assertEqual(windows[-1][1], datetime(2025, 12, 31))
        for start, end in windows:
            self.assertLessEqual((end - start).days + 1, 31)

    def test_globe_chunks_series_longer_than_31_days(self):
        rows = []
        day = datetime(2024, 7, 1)
        end = datetime(2024, 8, 15)
        while day <= end:
            for hour in range(24):
                rows.append({
                    "time": day.strftime("%Y-%m-%d") + f"T{hour:02d}:00",
                    "tair_c": 20.0 + hour * 0.1,
                    "sw_down": 0.0 if hour < 6 or hour > 18 else 400.0,
                    "rh": 0.4,
                    "wind": 3.0,
                    "precip_mm": 0.0,
                })
            day += timedelta(days=1)
        steps = []
        out = run_globe({
            "scale": "point",
            "start": "2024-07-01",
            "end": "2024-08-15",
            "weather": "archive",
            "place": {"name": "Beijing", "lat": 39.9, "lon": 116.41},
            "series": [{"name": "Beijing", "rows": rows}],
        }, on_progress=steps.append)
        self.assertEqual(out["chunks"], 2)
        self.assertEqual(out["start"], "2024-07-01")
        self.assertEqual(out["end"], "2024-08-15")
        self.assertGreaterEqual(len(steps), 2)
        self.assertGreater(out["members"][0]["checks"]["n_hours"], 24)

    def test_execute_plan_runs_without_calling_the_model(self):
        steps = []
        out = execute_plan(
            {
                "action": "run",
                "place": {"name": "Beijing", "label": "Beijing", "lat": 39.90, "lon": 116.41},
                "start": "2024-07-01",
                "end": "2024-07-01",
                "scale": "point",
                "forcing": "open-meteo",
                "weather": "clear-sky",
                "engine": "clmu",
                "spinup_days": 0,
                "download": False,
                "run": True,
                "framework": "camel",
                "reply": "Run CLMU for Beijing.",
            },
            {"text": "run clmu", "place": {"name": "Beijing", "lat": 39.90, "lon": 116.41}},
            on_step=steps.append,
        )
        self.assertTrue(any(step["tool"] == "run_clmu" for step in steps))
        self.assertEqual(out["action"], "run")
        self.assertEqual(out["framework"], "camel")
        self.assertIn("result", out)

    def test_jules_surface_overlay_uses_clmu_aliases(self):
        src = Path("/datadisk1/zhangyu/code/jules/runs/kcl_default/namelists")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            shutil.copy(src / "urban.nml", dest / "urban.nml")
            shutil.copy(src / "ancillaries.nml", dest / "ancillaries.nml")
            out = apply_urban_surface(dest, {"canyon_hwr": 1.6, "ht_roof": 20.0, "wtlunit_roof": 0.4})
            text = (dest / "urban.nml").read_text()
            self.assertIn("l_urban_empirical=.false.", text)
            self.assertAlmostEqual(out["hwr"], 1.6)
            self.assertAlmostEqual(out["hgt"], 20.0)
            self.assertAlmostEqual(out["wrr"], 0.6, places=2)


class ContainerContractTests(unittest.TestCase):
    def test_clmu_case_writes_output(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent / "containers" / "clmu"))
        from run import run_case

        example = Path(__file__).resolve().parent / "containers" / "clmu" / "example"
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            for item in example.iterdir():
                shutil.copy(item, dest / item.name)
            result = run_case(dest)
            self.assertTrue((dest / "output" / "result.json").is_file())
            self.assertTrue((dest / "output" / "hours.csv").is_file())
            self.assertGreater(result["forcing_rows"], 20)
            self.assertAlmostEqual(result["params"]["ht_roof"], 17.23, places=2)


if __name__ == "__main__":
    unittest.main()
