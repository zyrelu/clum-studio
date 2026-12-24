"""Country and city catalog for the globe. Boxes are approximate, for picking a country from a click."""

from __future__ import annotations

import math

COUNTRIES = [
    {
        "id": "cn", "name": "China", "south": 18.0, "north": 53.6, "west": 73.5, "east": 135.0,
        "cities": [
            {"name": "Beijing", "lat": 39.90, "lon": 116.41, "preset": "HD"},
            {"name": "Shanghai", "lat": 31.23, "lon": 121.47, "preset": "TBD"},
            {"name": "Guangzhou", "lat": 23.13, "lon": 113.26, "preset": "HD"},
            {"name": "Chengdu", "lat": 30.57, "lon": 104.07, "preset": "MD"},
            {"name": "Wuhan", "lat": 30.59, "lon": 114.31, "preset": "HD"},
            {"name": "Urumqi", "lat": 43.83, "lon": 87.62, "preset": "MD"},
            {"name": "Harbin", "lat": 45.80, "lon": 126.53, "preset": "MD"},
        ],
    },
    {
        "id": "jp", "name": "Japan", "south": 30.0, "north": 45.6, "west": 129.0, "east": 146.0,
        "cities": [
            {"name": "Tokyo", "lat": 35.68, "lon": 139.69, "preset": "TBD"},
            {"name": "Osaka", "lat": 34.69, "lon": 135.50, "preset": "HD"},
            {"name": "Sapporo", "lat": 43.06, "lon": 141.35, "preset": "MD"},
            {"name": "Fukuoka", "lat": 33.59, "lon": 130.40, "preset": "HD"},
        ],
    },
    {
        "id": "kr", "name": "South Korea", "south": 33.0, "north": 38.8, "west": 125.5, "east": 129.6,
        "cities": [
            {"name": "Seoul", "lat": 37.57, "lon": 126.98, "preset": "TBD"},
            {"name": "Busan", "lat": 35.18, "lon": 129.08, "preset": "HD"},
        ],
    },
    {
        "id": "in", "name": "India", "south": 6.5, "north": 33.2, "west": 68.0, "east": 89.6,
        "cities": [
            {"name": "Delhi", "lat": 28.61, "lon": 77.21, "preset": "HD"},
            {"name": "Mumbai", "lat": 19.08, "lon": 72.88, "preset": "TBD"},
            {"name": "Bengaluru", "lat": 12.97, "lon": 77.59, "preset": "HD"},
            {"name": "Kolkata", "lat": 22.57, "lon": 88.36, "preset": "HD"},
            {"name": "Chennai", "lat": 13.08, "lon": 80.27, "preset": "MD"},
        ],
    },
    {
        "id": "th", "name": "Thailand", "south": 5.5, "north": 20.5, "west": 97.3, "east": 105.7,
        "cities": [
            {"name": "Bangkok", "lat": 13.76, "lon": 100.50, "preset": "HD"},
            {"name": "Chiang Mai", "lat": 18.79, "lon": 98.98, "preset": "MD"},
        ],
    },
    {
        "id": "sg", "name": "Singapore", "south": 1.15, "north": 1.48, "west": 103.6, "east": 104.1,
        "cities": [{"name": "Singapore", "lat": 1.35, "lon": 103.82, "preset": "TBD"}],
    },
    {
        "id": "id", "name": "Indonesia", "south": -11.0, "north": 6.2, "west": 95.0, "east": 141.0,
        "cities": [
            {"name": "Jakarta", "lat": -6.21, "lon": 106.85, "preset": "HD"},
            {"name": "Surabaya", "lat": -7.25, "lon": 112.75, "preset": "HD"},
            {"name": "Medan", "lat": 3.59, "lon": 98.67, "preset": "MD"},
        ],
    },
    {
        "id": "au", "name": "Australia", "south": -44.0, "north": -10.0, "west": 112.0, "east": 154.0,
        "cities": [
            {"name": "Sydney", "lat": -33.87, "lon": 151.21, "preset": "HD"},
            {"name": "Melbourne", "lat": -37.81, "lon": 144.96, "preset": "HD"},
            {"name": "Brisbane", "lat": -27.47, "lon": 153.03, "preset": "MD"},
            {"name": "Perth", "lat": -31.95, "lon": 115.86, "preset": "MD"},
        ],
    },
    {
        "id": "gb", "name": "United Kingdom", "south": 49.8, "north": 59.0, "west": -8.7, "east": 1.8,
        "cities": [
            {"name": "London", "lat": 51.51, "lon": -0.12, "preset": "HD"},
            {"name": "Manchester", "lat": 53.48, "lon": -2.24, "preset": "HD"},
            {"name": "Edinburgh", "lat": 55.95, "lon": -3.19, "preset": "MD"},
        ],
    },
    {
        "id": "fr", "name": "France", "south": 42.3, "north": 51.1, "west": -5.2, "east": 8.3,
        "cities": [
            {"name": "Paris", "lat": 48.86, "lon": 2.35, "preset": "TBD"},
            {"name": "Lyon", "lat": 45.76, "lon": 4.84, "preset": "HD"},
            {"name": "Marseille", "lat": 43.30, "lon": 5.37, "preset": "HD"},
        ],
    },
    {
        "id": "de", "name": "Germany", "south": 47.2, "north": 55.1, "west": 5.8, "east": 15.1,
        "cities": [
            {"name": "Berlin", "lat": 52.52, "lon": 13.41, "preset": "HD"},
            {"name": "Munich", "lat": 48.14, "lon": 11.58, "preset": "HD"},
            {"name": "Hamburg", "lat": 53.55, "lon": 9.99, "preset": "MD"},
        ],
    },
    {
        "id": "es", "name": "Spain", "south": 36.0, "north": 43.8, "west": -9.4, "east": 3.4,
        "cities": [
            {"name": "Madrid", "lat": 40.42, "lon": -3.70, "preset": "HD"},
            {"name": "Barcelona", "lat": 41.39, "lon": 2.17, "preset": "TBD"},
        ],
    },
    {
        "id": "it", "name": "Italy", "south": 36.6, "north": 47.1, "west": 6.6, "east": 18.6,
        "cities": [
            {"name": "Rome", "lat": 41.90, "lon": 12.50, "preset": "HD"},
            {"name": "Milan", "lat": 45.46, "lon": 9.19, "preset": "TBD"},
        ],
    },
    {
        "id": "nl", "name": "Netherlands", "south": 50.7, "north": 53.6, "west": 3.3, "east": 7.3,
        "cities": [{"name": "Amsterdam", "lat": 52.37, "lon": 4.90, "preset": "HD"}],
    },
    {
        "id": "se", "name": "Sweden", "south": 55.3, "north": 69.1, "west": 11.0, "east": 24.2,
        "cities": [
            {"name": "Stockholm", "lat": 59.33, "lon": 18.07, "preset": "HD"},
            {"name": "Gothenburg", "lat": 57.71, "lon": 11.97, "preset": "MD"},
        ],
    },
    {
        "id": "ru", "name": "Russia", "south": 41.2, "north": 77.0, "west": 27.0, "east": 180.0,
        "cities": [
            {"name": "Moscow", "lat": 55.76, "lon": 37.62, "preset": "HD"},
            {"name": "Saint Petersburg", "lat": 59.93, "lon": 30.34, "preset": "HD"},
            {"name": "Novosibirsk", "lat": 55.03, "lon": 82.92, "preset": "MD"},
            {"name": "Vladivostok", "lat": 43.12, "lon": 131.89, "preset": "MD"},
        ],
    },
    {
        "id": "eg", "name": "Egypt", "south": 22.0, "north": 31.7, "west": 24.7, "east": 36.9,
        "cities": [
            {"name": "Cairo", "lat": 30.04, "lon": 31.24, "preset": "HD"},
            {"name": "Alexandria", "lat": 31.20, "lon": 29.92, "preset": "MD"},
        ],
    },
    {
        "id": "za", "name": "South Africa", "south": -35.0, "north": -22.1, "west": 16.4, "east": 33.0,
        "cities": [
            {"name": "Johannesburg", "lat": -26.20, "lon": 28.05, "preset": "HD"},
            {"name": "Cape Town", "lat": -33.93, "lon": 18.42, "preset": "MD"},
        ],
    },
    {
        "id": "ng", "name": "Nigeria", "south": 4.2, "north": 13.9, "west": 2.7, "east": 14.7,
        "cities": [
            {"name": "Lagos", "lat": 6.52, "lon": 3.38, "preset": "HD"},
            {"name": "Abuja", "lat": 9.06, "lon": 7.49, "preset": "MD"},
        ],
    },
    {
        "id": "ke", "name": "Kenya", "south": -4.7, "north": 5.0, "west": 33.9, "east": 41.9,
        "cities": [{"name": "Nairobi", "lat": -1.29, "lon": 36.82, "preset": "HD"}],
    },
    {
        "id": "ma", "name": "Morocco", "south": 21.0, "north": 35.9, "west": -17.1, "east": -1.0,
        "cities": [{"name": "Casablanca", "lat": 33.57, "lon": -7.59, "preset": "HD"}],
    },
    {
        "id": "us", "name": "United States", "south": 24.4, "north": 49.4, "west": -125.0, "east": -66.9,
        "cities": [
            {"name": "New York", "lat": 40.71, "lon": -74.01, "preset": "TBD"},
            {"name": "Los Angeles", "lat": 34.05, "lon": -118.24, "preset": "HD"},
            {"name": "Chicago", "lat": 41.88, "lon": -87.63, "preset": "HD"},
            {"name": "Houston", "lat": 29.76, "lon": -95.37, "preset": "MD"},
            {"name": "Phoenix", "lat": 33.45, "lon": -112.07, "preset": "MD"},
            {"name": "Seattle", "lat": 47.61, "lon": -122.33, "preset": "HD"},
        ],
    },
    {
        "id": "ca", "name": "Canada", "south": 41.6, "north": 69.0, "west": -141.0, "east": -52.6,
        "cities": [
            {"name": "Toronto", "lat": 43.65, "lon": -79.38, "preset": "HD"},
            {"name": "Vancouver", "lat": 49.28, "lon": -123.12, "preset": "HD"},
            {"name": "Montreal", "lat": 45.50, "lon": -73.57, "preset": "HD"},
        ],
    },
    {
        "id": "mx", "name": "Mexico", "south": 14.5, "north": 32.7, "west": -118.4, "east": -86.7,
        "cities": [
            {"name": "Mexico City", "lat": 19.43, "lon": -99.13, "preset": "TBD"},
            {"name": "Guadalajara", "lat": 20.67, "lon": -103.35, "preset": "HD"},
        ],
    },
    {
        "id": "br", "name": "Brazil", "south": -33.8, "north": 5.3, "west": -74.0, "east": -34.7,
        "cities": [
            {"name": "Sao Paulo", "lat": -23.55, "lon": -46.63, "preset": "TBD"},
            {"name": "Rio de Janeiro", "lat": -22.91, "lon": -43.17, "preset": "HD"},
            {"name": "Brasilia", "lat": -15.79, "lon": -47.88, "preset": "MD"},
            {"name": "Manaus", "lat": -3.12, "lon": -60.02, "preset": "MD"},
        ],
    },
    {
        "id": "ar", "name": "Argentina", "south": -55.1, "north": -21.8, "west": -73.6, "east": -53.6,
        "cities": [
            {"name": "Buenos Aires", "lat": -34.60, "lon": -58.38, "preset": "HD"},
            {"name": "Cordoba", "lat": -31.42, "lon": -64.18, "preset": "MD"},
        ],
    },
    {
        "id": "cl", "name": "Chile", "south": -56.0, "north": -17.5, "west": -75.7, "east": -66.9,
        "cities": [{"name": "Santiago", "lat": -33.45, "lon": -70.67, "preset": "HD"}],
    },
    {
        "id": "ae", "name": "United Arab Emirates", "south": 22.6, "north": 26.1, "west": 51.5, "east": 56.4,
        "cities": [{"name": "Dubai", "lat": 25.20, "lon": 55.27, "preset": "TBD"}],
    },
    {
        "id": "sa", "name": "Saudi Arabia", "south": 16.3, "north": 32.2, "west": 34.5, "east": 55.7,
        "cities": [
            {"name": "Riyadh", "lat": 24.71, "lon": 46.68, "preset": "HD"},
            {"name": "Jeddah", "lat": 21.49, "lon": 39.19, "preset": "HD"},
        ],
    },
    {
        "id": "tr", "name": "Turkey", "south": 35.8, "north": 42.1, "west": 26.0, "east": 44.8,
        "cities": [
            {"name": "Istanbul", "lat": 41.01, "lon": 28.98, "preset": "HD"},
            {"name": "Ankara", "lat": 39.93, "lon": 32.86, "preset": "MD"},
        ],
    },
    {
        "id": "ir", "name": "Iran", "south": 25.0, "north": 39.8, "west": 44.0, "east": 63.3,
        "cities": [{"name": "Tehran", "lat": 35.69, "lon": 51.39, "preset": "HD"}],
    },
    {
        "id": "pk", "name": "Pakistan", "south": 23.6, "north": 37.1, "west": 60.9, "east": 75.5,
        "cities": [
            {"name": "Karachi", "lat": 24.86, "lon": 67.01, "preset": "HD"},
            {"name": "Lahore", "lat": 31.52, "lon": 74.36, "preset": "HD"},
        ],
    },
]


def _inside(country: dict, lat: float, lon: float) -> bool:
    if not (country["south"] <= lat <= country["north"]):
        return False
    west, east = country["west"], country["east"]
    if west <= east:
        return west <= lon <= east
    return lon >= west or lon <= east


def _dist2(lat: float, lon: float, city: dict) -> float:
    scale = max(0.25, abs(math.cos(math.radians(lat))))
    return (city["lat"] - lat) ** 2 + ((city["lon"] - lon) * scale) ** 2


def locate(lat: float, lon: float) -> dict:
    lat = float(lat)
    lon = float(lon)
    hits = [country for country in COUNTRIES if _inside(country, lat, lon)]
    nearest = None
    if hits:
        country = min(hits, key=lambda item: min(_dist2(lat, lon, city) for city in item["cities"]))
        nearest = min(country["cities"], key=lambda city: _dist2(lat, lon, city))
    else:
        country = None
        best = 1e9
        for item in COUNTRIES:
            city = min(item["cities"], key=lambda candidate: _dist2(lat, lon, candidate))
            distance = _dist2(lat, lon, city)
            if distance < best:
                best = distance
                country = item
                nearest = city
        if best > 36:
            country = None
            nearest = None
    label = "Selected point"
    if country is not None:
        label = country["name"]
        if nearest is not None and _dist2(lat, lon, nearest) <= 4.0:
            label = f"{nearest['name']}, {country['name']}"
    return {
        "lat": round(lat, 3),
        "lon": round(lon, 3),
        "country": None if country is None else country["name"],
        "country_id": None if country is None else country["id"],
        "name": label,
        "label": label,
        "cities": [] if country is None else country["cities"],
    }


def by_id(country_id: str) -> dict:
    for country in COUNTRIES:
        if country["id"] == country_id or country["name"].lower() == country_id.lower():
            return country
    raise KeyError(f"unknown country {country_id}")


def search(query: str, limit: int = 12) -> list[dict]:
    text = (query or "").strip().lower()
    if len(text) < 1:
        return []
    rows = []
    for country in COUNTRIES:
        if text in country["name"].lower():
            capital = country["cities"][0]
            rows.append({
                "kind": "country",
                "label": country["name"],
                "country": country["name"],
                "country_id": country["id"],
                "lat": capital["lat"],
                "lon": capital["lon"],
                "cities": country["cities"],
            })
        for city in country["cities"]:
            if text in city["name"].lower():
                rows.append({
                    "kind": "city",
                    "label": f"{city['name']}, {country['name']}",
                    "country": country["name"],
                    "country_id": country["id"],
                    "lat": city["lat"],
                    "lon": city["lon"],
                    "preset": city["preset"],
                    "cities": country["cities"],
                })
    return rows[:limit]


def catalog() -> list[dict]:
    rows = []
    for country in COUNTRIES:
        rows.append({
            "id": country["id"],
            "name": country["name"],
            "cities": country["cities"],
        })
    return rows
