"""Turn a short request into a place, period, and simulation scale."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from clmu_column import clamp_spinup_days
from places import catalog, search


def _load_dotenv() -> None:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

LLM_URL = os.environ.get("STUDIO_LLM_URL", "")
LLM_MODEL = os.environ.get("STUDIO_LLM_MODEL", "DeepSeek-V4.1-Flash-1214")
LLM_API_KEY = os.environ.get("STUDIO_LLM_API_KEY", "")
_STAMP = "%Y-%m-%d"
_SCALES = {"point", "district", "city", "country"}
_PRESETS = {"MD", "HD", "TBD", "USURF"}
_ENGINES = {"clmu", "urban_heat", "urban_fabric", "urban_simple"}

ALIASES = {
    "北京": "Beijing",
    "上海": "Shanghai",
    "广州": "Guangzhou",
    "成都": "Chengdu",
    "武汉": "Wuhan",
    "乌鲁木齐": "Urumqi",
    "哈尔滨": "Harbin",
    "东京": "Tokyo",
    "大阪": "Osaka",
    "札幌": "Sapporo",
    "福冈": "Fukuoka",
    "首尔": "Seoul",
    "釜山": "Busan",
    "德里": "Delhi",
    "孟买": "Mumbai",
    "班加罗尔": "Bengaluru",
    "加尔各答": "Kolkata",
    "金奈": "Chennai",
    "曼谷": "Bangkok",
    "清迈": "Chiang Mai",
    "新加坡": "Singapore",
    "雅加达": "Jakarta",
    "泗水": "Surabaya",
    "悉尼": "Sydney",
    "墨尔本": "Melbourne",
    "布里斯班": "Brisbane",
    "珀斯": "Perth",
    "伦敦": "London",
    "曼彻斯特": "Manchester",
    "爱丁堡": "Edinburgh",
    "巴黎": "Paris",
    "里昂": "Lyon",
    "马赛": "Marseille",
    "柏林": "Berlin",
    "慕尼黑": "Munich",
    "汉堡": "Hamburg",
    "马德里": "Madrid",
    "巴塞罗那": "Barcelona",
    "罗马": "Rome",
    "米兰": "Milan",
    "阿姆斯特丹": "Amsterdam",
    "斯德哥尔摩": "Stockholm",
    "莫斯科": "Moscow",
    "圣彼得堡": "Saint Petersburg",
    "新西伯利亚": "Novosibirsk",
    "符拉迪沃斯托克": "Vladivostok",
    "开罗": "Cairo",
    "亚历山大": "Alexandria",
    "约翰内斯堡": "Johannesburg",
    "开普敦": "Cape Town",
    "拉各斯": "Lagos",
    "阿布贾": "Abuja",
    "内罗毕": "Nairobi",
    "卡萨布兰卡": "Casablanca",
    "纽约": "New York",
    "洛杉矶": "Los Angeles",
    "芝加哥": "Chicago",
    "休斯顿": "Houston",
    "凤凰城": "Phoenix",
    "西雅图": "Seattle",
    "多伦多": "Toronto",
    "温哥华": "Vancouver",
    "蒙特利尔": "Montreal",
    "墨西哥城": "Mexico City",
    "瓜达拉哈拉": "Guadalajara",
    "圣保罗": "Sao Paulo",
    "里约": "Rio de Janeiro",
    "巴西利亚": "Brasilia",
    "马瑙斯": "Manaus",
    "布宜诺斯艾利斯": "Buenos Aires",
    "科尔多瓦": "Cordoba",
    "圣地亚哥": "Santiago",
    "迪拜": "Dubai",
    "利雅得": "Riyadh",
    "吉达": "Jeddah",
    "伊斯坦布尔": "Istanbul",
    "安卡拉": "Ankara",
    "德黑兰": "Tehran",
    "卡拉奇": "Karachi",
    "拉合尔": "Lahore",
    "中国": "China",
    "日本": "Japan",
    "韩国": "South Korea",
    "印度": "India",
    "泰国": "Thailand",
    "印度尼西亚": "Indonesia",
    "印尼": "Indonesia",
    "澳大利亚": "Australia",
    "澳洲": "Australia",
    "英国": "United Kingdom",
    "法国": "France",
    "德国": "Germany",
    "西班牙": "Spain",
    "意大利": "Italy",
    "荷兰": "Netherlands",
    "瑞典": "Sweden",
    "俄罗斯": "Russia",
    "埃及": "Egypt",
    "南非": "South Africa",
    "尼日利亚": "Nigeria",
    "肯尼亚": "Kenya",
    "摩洛哥": "Morocco",
    "美国": "United States",
    "加拿大": "Canada",
    "墨西哥": "Mexico",
    "巴西": "Brazil",
    "阿根廷": "Argentina",
    "智利": "Chile",
    "阿联酋": "United Arab Emirates",
    "沙特": "Saudi Arabia",
    "土耳其": "Turkey",
    "伊朗": "Iran",
    "巴基斯坦": "Pakistan",
}


def interpret(payload: dict) -> dict:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ValueError("type a request first")
    if len(text) > 800:
        raise ValueError("keep the request under 800 characters")
    if not LLM_URL:
        return _normalize(_rules(text, payload), text, "rules")
    source = LLM_MODEL
    try:
        raw = _ask_model(text, payload)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError) as exc:
        print(f"[studio] LLM fallback to rules: {type(exc).__name__}: {exc}", flush=True)
        raw = _rules(text, payload)
        source = "rules"
    return _normalize(raw, text, source)


def _catalog_text() -> str:
    lines = []
    for country in catalog():
        names = ", ".join(city["name"] for city in country["cities"])
        lines.append(f"{country['name']}: {names}")
    return "\n".join(lines)


def _ask_model(text: str, payload: dict) -> dict:
    current = {
        "place": (payload.get("place") or {}).get("label"),
        "scale": payload.get("scale"),
        "preset": payload.get("preset"),
        "forcing": payload.get("forcing"),
        "spinup_days": payload.get("spinup_days"),
        "engine": payload.get("engine"),
        "start": payload.get("start"),
        "end": payload.get("end"),
    }
    system = (
        "You convert one request about an urban land-surface simulation into JSON. "
        "Reply with a single JSON object and no markdown. "
        "Fields: action (run, set, or explain), place (a catalog name or null), "
        "start (YYYY-MM-DD or null), end (YYYY-MM-DD or null), "
        "scale (point, district, city, country, or null), "
        "preset (USURF or null), weather (archive, clear-sky, or null), "
        "forcing (open-meteo, open-meteo-era5-land, open-meteo-ifs, open-meteo-gfs, open-meteo-icon, open-meteo-best, open-meteo-key, nasa-power, cds-era5, visualcrossing, or null), "
        "spinup_days (0, 3, 7, 365, 1825, 3650, 7300; years are 365-day units, default 3), "
        "engine (clmu, urban_heat, urban_fabric, urban_simple, or null), "
        "reply (one short sentence in English). "
        "action is run only when the user asks to simulate or run. "
        "Keep the user's full start and end dates. Do not clip to 31 days. "
        "A request for 2024 to 2025 is 2024-01-01 to 2025-12-31. A named year is that calendar year. "
        "era5 maps to forcing open-meteo. era5-land maps to open-meteo-era5-land. "
        "weather is archive when they download, name ERA5, NASA, GFS, ICON, or any archive. "
        "CLMU always uses U-Surf 1 km morphology at the city. "
        "CLMU is the canyon column. JULES is urban_heat unless the user asks for fabric or simple. "
        "Use clear-sky unless they ask to download observations or name an archive. "
        "ERA5, ERA5-Land, ECMWF IFS, NASA POWER, GFS, ICON, and best-match need no key. "
        "cds-era5, open-meteo-key, and visualcrossing need an API key popup. "
        "CLMU spin-up loops a climatological year for multi-year requests, or the analysis period for short spin-up. Default 3 days. 10 years is spinup_days=3650. "
        "If the month has no year, use 2024. A week is 7 days and includes the last day. "
        "July's first week is 2024-07-01 to 2024-07-07. "
        "Keep an existing field when the user does not change it. "
        "Catalog:\n" + _catalog_text()
    )
    content = _complete([
        {"role": "system", "content": system},
        {"role": "user", "content": "Current settings: " + json.dumps(current, ensure_ascii=False) + "\nRequest: " + text},
    ])
    return _parse_json(content)


def _complete(messages: list[dict]) -> str:
    if not LLM_URL:
        raise urllib.error.URLError("STUDIO_LLM_URL is not configured")
    url = LLM_URL.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = url + "/v1/chat/completions"
    body = json.dumps({
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 800,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    headers = {"Content-Type": "application/json"}
    if LLM_API_KEY:
        headers["Authorization"] = f"Bearer {LLM_API_KEY}"
    request = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(request, timeout=90) as response:
        data = json.loads(response.read().decode())
    message = data["choices"][0]["message"]
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    content = str(content).strip()
    if not content:
        content = str(message.get("reasoning") or "").strip()
    return content


def _parse_json(content: str) -> dict:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?", "", content).strip()
        content = re.sub(r"```$", "", content).strip()
    start = content.find("{")
    end = content.rfind("}")
    if start < 0 or end <= start:
        raise json.JSONDecodeError("no object", content, 0)
    parsed = json.loads(content[start:end + 1])
    if not isinstance(parsed, dict):
        raise json.JSONDecodeError("not an object", content, 0)
    return parsed


def _rules(text: str, payload: dict) -> dict:
    lower = text.lower()
    place = _alias_in(text)
    start = payload.get("start") or "2024-07-01"
    end = payload.get("end") or "2024-07-07"
    found_dates = re.findall(r"(20\d{2})-(\d{2})-(\d{2})", text)
    year_span = re.search(r"(20\d{2})\s*(?:to|-|–|—|/|至)\s*(20\d{2})", text, flags=re.I)
    if len(found_dates) >= 2:
        start = "-".join(found_dates[0])
        end = "-".join(found_dates[1])
    elif len(found_dates) == 1:
        start = "-".join(found_dates[0])
        end = start
    elif year_span:
        start = f"{year_span.group(1)}-01-01"
        end = f"{year_span.group(2)}-12-31"
    else:
        month = _month(text)
        if month:
            start = f"2024-{month:02d}-01"
            end = f"2024-{month:02d}-07" if _week(text) else _month_end(2024, month)
    scale = payload.get("scale") or "point"
    if any(word in text for word in ("国家", "全国")) or "country" in lower:
        scale = "country"
    elif any(word in text for word in ("街区", "街道")) or "district" in lower:
        scale = "district"
    elif "城市" in text or re.search(r"\bcity\b", lower):
        scale = "city"
    elif any(word in text for word in ("单点", "一个点")) or re.search(r"\bpoint\b", lower):
        scale = "point"
    preset = "USURF"
    weather = "archive" if (
        any(word in text for word in ("下载", "观测", "档案"))
        or any(word in lower for word in ("download", "archive", "era5", "forcing", "nasa"))
    ) else "clear-sky"
    forcing = "open-meteo"
    if "nasa" in lower or "power" in lower:
        forcing = "nasa-power"
        weather = "archive"
    elif "era5-land" in lower or "era5 land" in lower or "era5land" in lower:
        forcing = "open-meteo-era5-land"
        weather = "archive"
    elif "era5" in lower:
        forcing = "open-meteo"
        weather = "archive"
    elif "ifs" in lower or "ecmwf" in lower:
        forcing = "open-meteo-ifs"
        weather = "archive"
    elif "icon" in lower:
        forcing = "open-meteo-icon"
        weather = "archive"
    elif "gfs" in lower or "noaa" in lower:
        forcing = "open-meteo-gfs"
        weather = "archive"
    elif "best match" in lower or "best-match" in lower:
        forcing = "open-meteo-best"
        weather = "archive"
    elif "cds" in lower or "copernicus" in lower:
        forcing = "cds-era5"
        weather = "archive"
    elif "visual" in lower and "crossing" in lower:
        forcing = "visualcrossing"
        weather = "archive"
    elif "apikey" in lower or "api key" in lower:
        forcing = "open-meteo-key"
        weather = "archive"
    spinup_days = 3
    if any(word in text for word in ("不预热", "无预热", "no spin")):
        spinup_days = 0
    else:
        years = re.search(r"(\d+)\s*(年|years?)", text, flags=re.I)
        days = re.search(r"(\d+)\s*(天|日|days?)", text, flags=re.I)
        if years and any(word in text for word in ("预热", "spin", "spin-up", "spinup")):
            spinup_days = int(years.group(1)) * 365
        elif days and any(word in text for word in ("预热", "spin", "spin-up", "spinup")):
            spinup_days = int(days.group(1))
        elif years:
            spinup_days = int(years.group(1)) * 365
    engine = "urban_heat" if "jules" in lower or "JULES" in text else ("clmu" if "clmu" in lower else None)
    if any(word in lower for word in ("fabric", "形态")):
        engine = "urban_fabric"
    elif "simple" in lower:
        engine = "urban_simple"
    action = "explain" if (
        any(word in text for word in ("什么是", "解释", "区别"))
        or any(word in lower for word in ("what is", "explain", "difference"))
    ) else "set"
    if any(word in text for word in ("跑", "模拟", "运行", "计算")) or re.search(r"\b(run|simulate)\b", lower):
        action = "run"
    return {
        "action": action,
        "place": place,
        "start": start,
        "end": end,
        "scale": scale,
        "preset": preset,
        "weather": weather,
        "forcing": forcing,
        "spinup_days": spinup_days,
        "engine": engine,
        "reply": "The model is not connected yet; settings were filled from keywords.",
    }


def _alias_in(text: str) -> str | None:
    ordered = sorted(ALIASES.items(), key=lambda item: len(item[0]), reverse=True)
    for alias, name in ordered:
        if alias in text:
            return name
    lower = text.lower()
    for name in sorted(set(ALIASES.values()), key=len, reverse=True):
        if name.lower() in lower:
            return name
    return None


def _month(text: str) -> int | None:
    names = {
        "一月": 1, "二月": 2, "三月": 3, "四月": 4, "五月": 5, "六月": 6,
        "七月": 7, "八月": 8, "九月": 9, "十月": 10, "十一月": 11, "十二月": 12,
    }
    for name, number in names.items():
        if name in text:
            return number
    match = re.search(r"(20\d{2})年\s*(\d{1,2})月", text)
    if match:
        return int(match.group(2))
    match = re.search(r"(\d{1,2})月", text)
    if match:
        return int(match.group(1))
    return None


def _week(text: str) -> bool:
    return any(word in text for word in ("一周", "第一周", "7天", "七天")) or "week" in text.lower()


def _month_end(year: int, month: int) -> str:
    if month == 12:
        nxt = datetime(year + 1, 1, 1)
    else:
        nxt = datetime(year, month + 1, 1)
    return (nxt - timedelta(days=1)).strftime(_STAMP)


def _normalize(raw: dict, text: str, source: str) -> dict:
    action = str(raw.get("action") or "set")
    if action not in {"run", "set", "explain"}:
        action = "set"
    scale = raw.get("scale")
    scale = str(scale) if scale in _SCALES else None
    preset = "USURF"
    weather = raw.get("weather")
    weather = str(weather) if weather in {"archive", "clear-sky"} else "clear-sky"
    forcing = raw.get("forcing")
    forcing = str(forcing) if forcing in {
        "open-meteo", "open-meteo-era5-land", "open-meteo-ifs", "open-meteo-gfs",
        "open-meteo-icon", "open-meteo-best", "open-meteo-key", "nasa-power",
        "cds-era5", "visualcrossing",
    } else None
    try:
        spinup_days = clamp_spinup_days(raw.get("spinup_days", 3), 3)
    except (TypeError, ValueError):
        spinup_days = 3
    engine = raw.get("engine")
    engine = str(engine) if engine in _ENGINES else None
    start = _date(raw.get("start"))
    end = _date(raw.get("end"))
    if start and end and end < start:
        end = start
    place = _resolve_place(raw.get("place") or _alias_in(text))
    if action == "run" and place is None:
        action = "set"
    reply = english_reply(str(raw.get("reply") or "").strip(), raw)
    return {
        "action": action,
        "place": place,
        "start": start,
        "end": end,
        "scale": scale,
        "preset": preset,
        "weather": weather,
        "forcing": forcing,
        "spinup_days": spinup_days,
        "engine": engine,
        "reply": reply,
        "source": source,
    }


_CJK = re.compile(r"[\u4e00-\u9fff]")


def english_reply(reply: str, raw: dict | None = None) -> str:
    """Keep model text when it is already English; otherwise summarize settings."""
    text = (reply or "").strip()
    if text and not _CJK.search(text):
        return text
    raw = raw or {}
    place = raw.get("place")
    if isinstance(place, dict):
        place = place.get("label") or place.get("name")
    bits = []
    action = raw.get("action") or "set"
    if action == "run":
        bits.append("Ran CLMU")
    elif action == "explain":
        bits.append("Noted the request")
    else:
        bits.append("Updated settings")
    for item in (
        place,
        raw.get("start") and raw.get("end") and f"{raw.get('start')} to {raw.get('end')}",
        raw.get("forcing"),
        raw.get("weather"),
        None if raw.get("spinup_days") is None else f"spin-up {raw.get('spinup_days')} d",
    ):
        if item:
            bits.append(str(item))
    return bits[0] + (": " + " · ".join(bits[1:]) if len(bits) > 1 else ".")


def _date(value) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], _STAMP).strftime(_STAMP)
    except ValueError:
        return None


def _resolve_place(name) -> dict | None:
    if not name:
        return None
    token = ALIASES.get(str(name), str(name))
    matches = search(token, limit=5)
    if not matches:
        return None
    exact = [item for item in matches if item["label"].split(",")[0].lower() == token.lower() or item["label"].lower() == token.lower()]
    return (exact or matches)[0]
