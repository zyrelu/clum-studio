"""Plan-then-execute workflow for the urban land-surface studio.

CAMEL (or the DeepSeek JSON parser) produces one plan. Python then searches
the catalog, downloads forcing, samples U-Surf, and runs CLMU in 31-day
windows. A live on_step callback streams those steps to the Ask panel.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Callable

from api_keys import KeyRequired, list_sources, source_info
from intent import LLM_API_KEY, LLM_MODEL, LLM_URL, _normalize, english_reply
from places import search
from scales import period_windows, run_globe
from usurf import lookup as lookup_usurf
from weather import fetch_one

OnStep = Callable[[dict], None]

FORCING_ALIASES = {
    "era5": "open-meteo",
    "archive": "open-meteo",
    "era5-land": "open-meteo-era5-land",
    "era5_land": "open-meteo-era5-land",
    "era5land": "open-meteo-era5-land",
    "ifs": "open-meteo-ifs",
    "ecmwf": "open-meteo-ifs",
    "gfs": "open-meteo-gfs",
    "icon": "open-meteo-icon",
    "best": "open-meteo-best",
    "nasa": "nasa-power",
    "cds": "cds-era5",
}

TOOL_AGENTS = {
    "submit_plan": "planner",
    "search_place": "planner",
    "list_forcing_sources": "librarian",
    "download_forcing": "librarian",
    "lookup_surface": "surveyor",
    "run_clmu": "runner",
    "finish": "reporter",
}


def run_workflow(payload: dict, on_step: OnStep | None = None) -> dict:
    """One LLM plan, then a Python DAG. on_step receives live log rows."""
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ValueError("type a request first")
    plan = make_plan(payload)
    return execute_plan(plan, payload, on_step=on_step)


def make_plan(payload: dict) -> dict:
    """Ask CAMEL for one JSON plan; fall back to the studio parser, then rules."""
    text = str(payload.get("text") or "").strip()
    source = "camel"
    try:
        raw = _camel_plan(text, payload)
    except Exception as exc:
        try:
            from intent import _ask_model

            raw = _ask_model(text, payload)
            source = LLM_MODEL
        except Exception:
            from intent import _rules

            raw = _rules(text, payload)
            source = "rules"
            raw = dict(raw)
            raw["_plan_error"] = f"{type(exc).__name__}: {exc}"
    return _plan_from_raw(raw, payload, source, text)


def execute_plan(plan: dict, payload: dict, on_step: OnStep | None = None) -> dict:
    """Run the planned tools in Python. CLMU periods longer than 31 days are chunked."""
    crew = StudioCrew(payload, on_step=on_step)
    crew.framework = plan.get("framework") or "camel"
    error = plan.pop("_plan_error", None)
    crew._step(
        "submit_plan",
        True,
        " · ".join(
            part
            for part in (
                plan.get("action"),
                (plan.get("place") or {}).get("label") if isinstance(plan.get("place"), dict) else plan.get("place"),
                plan.get("start") and plan.get("end") and f"{plan['start']} to {plan['end']}",
                plan.get("forcing"),
                plan.get("weather"),
            )
            if part
        )
        or "plan ready",
    )
    if error:
        crew._step("submit_plan", False, f"planner fallback ({error})"[:240])
    place_spec = plan.get("place")
    if isinstance(place_spec, dict) and place_spec.get("lat") is not None:
        crew.place = place_spec
        crew.intent_raw["place"] = place_spec.get("label") or place_spec.get("name")
        crew._step("search_place", True, str(crew.intent_raw["place"] or "place"))
    elif place_spec:
        crew.search_place(str(place_spec.get("label") if isinstance(place_spec, dict) else place_spec))
    elif isinstance(payload.get("place"), dict) and payload["place"].get("lat") is not None:
        crew.place = payload["place"]
        crew.intent_raw["place"] = payload["place"].get("label") or payload["place"].get("name")
    forcing = FORCING_ALIASES.get(str(plan.get("forcing") or "").lower(), plan.get("forcing") or "open-meteo")
    crew.intent_raw["forcing"] = forcing
    crew.intent_raw["weather"] = plan.get("weather") or "clear-sky"
    crew.intent_raw["start"] = plan.get("start") or payload.get("start")
    crew.intent_raw["end"] = plan.get("end") or payload.get("end")
    crew.intent_raw["scale"] = plan.get("scale") or payload.get("scale") or "point"
    crew.intent_raw["engine"] = plan.get("engine") or payload.get("engine") or "clmu"
    crew.intent_raw["spinup_days"] = plan.get("spinup_days", payload.get("spinup_days", 3))
    crew.intent_raw["action"] = plan.get("action") or "set"
    if plan.get("action") == "explain":
        crew.finish(plan.get("reply") or "Noted the request.", action="explain")
        return crew.pack(str(payload.get("text") or ""))
    place = crew.place or payload.get("place") or {}
    lat = float(place.get("lat") or 39.9)
    lon = float(place.get("lon") or 116.41)
    name = str(place.get("label") or place.get("name") or "point")
    start = str(crew.intent_raw.get("start") or "")
    end = str(crew.intent_raw.get("end") or "")
    want_download = (plan.get("weather") == "archive") or bool(plan.get("download"))
    want_run = plan.get("action") == "run" or bool(plan.get("run"))
    packed = None
    if want_download and start and end:
        packed = crew.download_forcing(lat, lon, start, end, forcing, name)
        if packed.get("needs_key"):
            crew.finish(
                "This archive needs an API key. Paste it in the popup.",
                action="set",
                forcing=forcing,
                weather="archive",
            )
            return crew.pack(str(payload.get("text") or ""))
        if not packed.get("ok"):
            crew.finish(english_reply(packed.get("error") or "Download failed.", crew.intent_raw), action="set")
            return crew.pack(str(payload.get("text") or ""))
    if want_run and (crew.intent_raw.get("engine") or "clmu") == "clmu" and start and end:
        crew.lookup_surface(lat, lon, name)
        globe_payload = {
            "engine": "clmu",
            "scale": crew.intent_raw.get("scale") or "point",
            "start": start,
            "end": end,
            "place": place if place.get("lat") is not None else {"name": name, "label": name, "lat": lat, "lon": lon},
            "weather": "archive" if want_download else (plan.get("weather") or "clear-sky"),
            "forcing": forcing,
            "spinup_days": crew.intent_raw.get("spinup_days", 3),
        }
        if packed and packed.get("ok"):
            globe_payload["series"] = [
                {
                    "name": name,
                    "lat": lat,
                    "lon": lon,
                    "rows": crew.forcing_rows or [],
                    "provider": packed.get("provider"),
                    "path": packed.get("path"),
                }
            ]
            globe_payload["weather"] = "archive"
        try:
            out = run_globe(globe_payload, on_progress=lambda step: crew._record(step))
        except KeyRequired as exc:
            crew.needs_key = exc.source
            crew._step("run_clmu", False, str(exc))
            crew.finish("This archive needs an API key. Paste it in the popup.", action="set")
            return crew.pack(str(payload.get("text") or ""))
        except (ValueError, OSError, KeyError) as exc:
            crew._step("run_clmu", False, str(exc))
            crew.finish(english_reply("", crew.intent_raw), action="set")
            return crew.pack(str(payload.get("text") or ""))
        crew.result = out
        crew.intent_raw["action"] = "run"
        crew.intent_raw["weather"] = out.get("weather") or crew.intent_raw.get("weather")
        stats = out.get("stats") or {}
        n_win = out.get("chunks") or 1
        crew._step(
            "run_clmu",
            True,
            f"{n_win} window(s) · canyon {stats.get('mean_canyon_c')}°C · spin-up {out.get('spinup_days')} d",
            silent_if_dup=True,
        )
        reply = english_reply(plan.get("reply") or "", {**crew.intent_raw, "action": "run", "place": name})
        extras = []
        if stats.get("mean_canyon_c") is not None:
            extras.append(f"mean canyon {stats['mean_canyon_c']}°C")
        if n_win > 1:
            extras.append(f"{n_win} windows covering {start} to {end}")
        if extras:
            reply = reply.rstrip(".") + "; " + "; ".join(extras) + "."
        crew.finish(reply, action="run", start=start, end=end, forcing=forcing, weather=out.get("weather"))
        return crew.pack(str(payload.get("text") or ""))
    crew.finish(english_reply(plan.get("reply") or "", crew.intent_raw), action=plan.get("action") or "set")
    return crew.pack(str(payload.get("text") or ""))


def _plan_from_raw(raw: dict, payload: dict, source: str, text: str) -> dict:
    intent = _normalize(raw, text, source)
    forcing = str(intent.get("forcing") or raw.get("forcing") or payload.get("forcing") or "open-meteo")
    intent["forcing"] = FORCING_ALIASES.get(forcing.lower(), forcing)
    if raw.get("download") or intent.get("weather") == "archive":
        intent["download"] = True
    if raw.get("run") or intent.get("action") == "run":
        intent["run"] = True
    intent["framework"] = "camel" if source == "camel" else source
    if raw.get("_plan_error"):
        intent["_plan_error"] = raw["_plan_error"]
    return intent


def _camel_plan(text: str, payload: dict) -> dict:
    from camel.agents import ChatAgent
    from camel.models import ModelFactory
    from camel.types import ModelPlatformType
    from intent import _parse_json

    model = ModelFactory.create(
        model_platform=ModelPlatformType.OPENAI_COMPATIBLE_MODEL,
        model_type=LLM_MODEL,
        url=_camel_url(),
        api_key=LLM_API_KEY or "EMPTY",
        model_config_dict={
            "temperature": 0,
            "max_tokens": 800,
            "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
        },
    )
    agent = ChatAgent(system_message=_PLAN_SYSTEM, model=model, max_iteration=1)
    current = json.dumps(
        {
            "place": (payload.get("place") or {}).get("label"),
            "start": payload.get("start"),
            "end": payload.get("end"),
            "scale": payload.get("scale"),
            "forcing": payload.get("forcing"),
            "spinup_days": payload.get("spinup_days"),
            "engine": payload.get("engine"),
        },
        ensure_ascii=False,
    )
    response = agent.step("Current settings: " + current + "\nRequest: " + text + "\nReturn the JSON plan only.")
    content = ""
    if getattr(response, "msg", None) is not None:
        content = str(response.msg.content or "")
    if not content:
        raise ValueError("empty planner reply")
    return _parse_json(content)


class StudioCrew:
    """Studio tools plus a live step log. Execution is driven by execute_plan()."""

    def __init__(self, payload: dict, on_step: OnStep | None = None):
        self.payload = payload
        self.on_step = on_step
        self.steps: list[dict] = []
        self.forcing_rows: list | None = None
        self.framework = "camel"
        self.intent_raw: dict[str, Any] = {
            "action": "set",
            "place": (payload.get("place") or {}).get("label") or (payload.get("place") or {}).get("name"),
            "start": payload.get("start"),
            "end": payload.get("end"),
            "scale": payload.get("scale") or "point",
            "forcing": payload.get("forcing") or "open-meteo",
            "weather": "clear-sky",
            "engine": payload.get("engine") or "clmu",
            "spinup_days": payload.get("spinup_days", 3),
            "reply": "",
        }
        self.result: dict | None = None
        self.needs_key: str | None = None
        self.place: dict | None = payload.get("place") if isinstance(payload.get("place"), dict) else None

    def search_place(self, query: str) -> dict:
        """Look up a catalog city or country by name. Returns coordinates and label."""
        hits = search(query, limit=5)
        self._step("search_place", True, query if not hits else hits[0].get("label") or query)
        if not hits:
            return {"ok": False, "error": "no catalog match", "query": query}
        self.place = hits[0]
        self.intent_raw["place"] = hits[0].get("label") or hits[0].get("name") or query
        return {"ok": True, "match": {k: hits[0].get(k) for k in ("label", "name", "lat", "lon", "kind", "country") if k in hits[0]}}

    def list_forcing_sources(self) -> dict:
        """List downloadable meteorological archives and whether they need an API key."""
        rows = list_sources()
        self._step("list_forcing_sources", True, f"{len(rows)} sources")
        return {
            "ok": True,
            "sources": [
                {"id": row["id"], "label": row["label"], "needs_key": row["needs_key"], "has_key": row.get("has_key")}
                for row in rows
            ],
        }

    def download_forcing(
        self,
        lat: float,
        lon: float,
        start: str,
        end: str,
        source: str = "open-meteo",
        name: str = "point",
    ) -> dict:
        """Download hourly forcing for one point. source is an id from list_forcing_sources."""
        try:
            source_info(source)
            packed = fetch_one({"name": name, "lat": float(lat), "lon": float(lon)}, _day(start), _day(end), source)
        except KeyRequired as exc:
            self.needs_key = exc.source
            self._step("download_forcing", False, str(exc))
            return {"ok": False, "needs_key": True, "source": exc.source, "error": str(exc)}
        except (ValueError, OSError) as exc:
            self._step("download_forcing", False, str(exc))
            return {"ok": False, "error": str(exc)}
        hours = len(packed.get("rows") or [])
        self.forcing_rows = packed.get("rows") or []
        self.intent_raw["weather"] = "archive"
        self.intent_raw["forcing"] = source
        self.intent_raw["start"] = start
        self.intent_raw["end"] = end
        self._step(
            "download_forcing",
            True,
            f"{source} {hours} h" + (" cached" if packed.get("cached") else " new"),
        )
        return {
            "ok": True,
            "hours": hours,
            "provider": packed.get("provider"),
            "cached": bool(packed.get("cached")),
            "path": packed.get("path"),
        }

    def lookup_surface(self, lat: float, lon: float, name: str = "point") -> dict:
        """Sample U-Surf 1 km urban morphology at a coordinate."""
        try:
            card = lookup_usurf(float(lat), float(lon), name)
        except (ValueError, FileNotFoundError, OSError) as exc:
            self._step("lookup_surface", False, str(exc))
            return {"ok": False, "error": str(exc)}
        self._step("lookup_surface", True, f"H {card.get('ht_roof')} m · H/W {card.get('canyon_hwr')}")
        return {
            "ok": True,
            "ht_roof": card.get("ht_roof"),
            "canyon_hwr": card.get("canyon_hwr"),
            "wtlunit_roof": card.get("wtlunit_roof"),
            "label": card.get("label"),
        }

    def run_clmu(
        self,
        lat: float,
        lon: float,
        start: str,
        end: str,
        name: str = "point",
        scale: str = "point",
        forcing: str = "open-meteo",
        weather: str = "archive",
        spinup_days: int = 3,
        engine: str = "clmu",
    ) -> dict:
        """Run the CLMU canyon column. Downloads archive forcing if weather is archive."""
        place = {"name": name, "label": name, "lat": float(lat), "lon": float(lon)}
        if self.place:
            place.update({k: self.place[k] for k in self.place if k in {"country", "country_id", "cities"}})
        payload = {
            "engine": engine or "clmu",
            "scale": scale or "point",
            "start": start,
            "end": end,
            "place": place,
            "weather": weather,
            "forcing": forcing,
            "spinup_days": spinup_days,
        }
        try:
            out = run_globe(payload)
        except KeyRequired as exc:
            self.needs_key = exc.source
            self._step("run_clmu", False, str(exc))
            return {"ok": False, "needs_key": True, "source": exc.source, "error": str(exc)}
        except (ValueError, OSError, KeyError) as exc:
            self._step("run_clmu", False, str(exc))
            return {"ok": False, "error": str(exc)}
        self.result = out
        self.intent_raw.update(
            {
                "action": "run",
                "start": start,
                "end": end,
                "scale": scale,
                "forcing": forcing,
                "weather": out.get("weather") or weather,
                "engine": "clmu",
                "spinup_days": spinup_days,
                "place": name,
            }
        )
        stats = out.get("stats") or {}
        self._step(
            "run_clmu",
            True,
            f"canyon {stats.get('mean_canyon_c')}°C · spin-up {out.get('spinup_days')} d",
        )
        return {
            "ok": True,
            "weather": out.get("weather"),
            "provider": out.get("weather_provider"),
            "mean_canyon_c": stats.get("mean_canyon_c"),
            "mean_air_c": stats.get("mean_air_c"),
            "spinup_days": out.get("spinup_days"),
            "spinup_note": out.get("spinup_note"),
            "hours": (out.get("members") or [{}])[0].get("checks", {}).get("n_hours"),
        }

    def finish(
        self,
        reply: str,
        action: str = "set",
        place: str | None = None,
        start: str | None = None,
        end: str | None = None,
        scale: str | None = None,
        forcing: str | None = None,
        weather: str | None = None,
        engine: str | None = None,
        spinup_days: int | None = None,
    ) -> dict:
        """Record the final user-facing reply and the settings the crew decided on."""
        self.intent_raw["reply"] = reply
        self.intent_raw["action"] = action
        if place:
            self.intent_raw["place"] = place
        if start:
            self.intent_raw["start"] = start
        if end:
            self.intent_raw["end"] = end
        if scale:
            self.intent_raw["scale"] = scale
        if forcing:
            self.intent_raw["forcing"] = forcing
        if weather:
            self.intent_raw["weather"] = weather
        if engine:
            self.intent_raw["engine"] = engine
        if spinup_days is not None:
            self.intent_raw["spinup_days"] = spinup_days
        self._step(
            "finish",
            True,
            " · ".join(
                part
                for part in (
                    action,
                    self.intent_raw.get("place"),
                    self.intent_raw.get("start") and self.intent_raw.get("end") and (
                        f"{self.intent_raw['start']} to {self.intent_raw['end']}"
                    ),
                    self.intent_raw.get("forcing"),
                    self.intent_raw.get("weather"),
                )
                if part
            )
            or "reply recorded",
        )
        return {"ok": True}

    def run_camel(self, text: str) -> dict:
        from camel.agents import ChatAgent
        from camel.models import ModelFactory
        from camel.types import ModelPlatformType

        model = ModelFactory.create(
            model_platform=ModelPlatformType.OPENAI_COMPATIBLE_MODEL,
            model_type=LLM_MODEL,
            url=_camel_url(),
            api_key=LLM_API_KEY or "EMPTY",
            model_config_dict={
                "temperature": 0,
                "max_tokens": 1200,
                "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
            },
        )
        agent = ChatAgent(
            system_message=_PLAN_SYSTEM,
            model=model,
            tools=[
                self.search_place,
                self.list_forcing_sources,
                self.download_forcing,
                self.lookup_surface,
                self.run_clmu,
                self.finish,
            ],
            max_iteration=8,
            tool_execution_timeout=180,
        )
        current = json.dumps(
            {
                "place": self.place,
                "start": self.payload.get("start"),
                "end": self.payload.get("end"),
                "scale": self.payload.get("scale"),
                "forcing": self.payload.get("forcing"),
                "spinup_days": self.payload.get("spinup_days"),
                "engine": self.payload.get("engine"),
            },
            ensure_ascii=False,
        )
        response = agent.step(
            "Current settings: " + current + "\nRequest: " + text + "\nCall tools, then finish()."
        )
        content = ""
        if getattr(response, "msg", None) is not None:
            content = str(response.msg.content or "")
        info = getattr(response, "info", None) or {}
        for call in info.get("tool_calls") or []:
            name = getattr(call, "name", None) or (call.get("name") if isinstance(call, dict) else None)
            if name:
                self._step(str(name), True, "camel tool", silent_if_dup=True)
        if content and not self.intent_raw.get("reply"):
            self.intent_raw["reply"] = content.strip()[:400]
        if not self.steps:
            from intent import interpret

            intent = interpret(self.payload if self.payload.get("text") else {**self.payload, "text": text})
            intent["framework"] = "camel-no-tools"
            intent["steps"] = [
                {
                    "agent": "planner",
                    "tool": "interpret",
                    "ok": True,
                    "detail": "model returned text without tool calls",
                }
            ]
            if content:
                intent["reply"] = english_reply(content.strip()[:400], intent)
            return intent
        return self.pack(text)

    def pack(self, text: str) -> dict:
        intent = _normalize(self.intent_raw, text, "camel")
        if self.place and not intent.get("place"):
            intent["place"] = self.place
        elif self.place and isinstance(intent.get("place"), dict):
            intent["place"] = {**self.place, **intent["place"]}
        intent["steps"] = self.steps
        intent["framework"] = self.framework
        if self.result:
            intent["result"] = self.result
            intent["action"] = "run"
            stats = self.result.get("stats") or {}
            extras = []
            if stats.get("mean_canyon_c") is not None:
                extras.append(f"mean canyon {stats['mean_canyon_c']}°C")
            if stats.get("mean_air_c") is not None:
                extras.append(f"mean air {stats['mean_air_c']}°C")
            if extras:
                base = english_reply(intent.get("reply") or "", intent)
                intent["reply"] = base.rstrip(".") + "; " + "; ".join(extras) + "."
        else:
            intent["reply"] = english_reply(intent.get("reply") or "", intent)
        if self.needs_key:
            intent["needs_key"] = True
            intent["source"] = self.needs_key
        return intent

    def _record(self, step: dict) -> None:
        tool = str(step.get("tool") or "run_clmu")
        self._step(tool, bool(step.get("ok", True)), str(step.get("detail") or ""), agent=step.get("agent"))

    def _step(self, tool: str, ok: bool, detail: str, silent_if_dup: bool = False, agent: str | None = None) -> None:
        if silent_if_dup and any(item.get("tool") == tool and item.get("detail") == str(detail)[:240] for item in self.steps):
            return
        row = {
            "agent": agent or TOOL_AGENTS.get(tool, "crew"),
            "tool": tool,
            "ok": bool(ok),
            "detail": str(detail)[:240],
        }
        self.steps.append(row)
        if self.on_step:
            self.on_step(row)


def _camel_url() -> str:
    if not LLM_URL:
        raise ValueError("STUDIO_LLM_URL is not configured")
    url = LLM_URL.rstrip("/")
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    if not url.endswith("/v1"):
        url = url + "/v1"
    return url


def _day(value: str) -> datetime:
    return datetime.strptime(str(value)[:10], "%Y-%m-%d")


_PLAN_SYSTEM = (
    "You are the CAMEL planner for an urban land-surface studio. "
    "Reply with a single JSON object in English and no markdown. "
    "Fields: action (run, set, or explain), place, start (YYYY-MM-DD), end (YYYY-MM-DD), "
    "scale (point, district, city, country), forcing, weather (archive or clear-sky), "
    "engine (clmu unless the user asks for JULES), spinup_days, download (boolean), "
    "run (boolean), reply (one short English sentence). "
    "Keep the user's full dates. Do not clip to 31 days. "
    "2024 to 2025 means 2024-01-01 to 2025-12-31. "
    "era5 maps to open-meteo. era5-land maps to open-meteo-era5-land. "
    "download and weather=archive when they want ERA5, NASA, GFS, ICON, or any archive. "
    "run is true only when they ask to simulate or run. "
    "CLMU always uses U-Surf. Default spin-up is 3 days."
)
