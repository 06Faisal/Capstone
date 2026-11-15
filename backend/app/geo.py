"""Places, travel times, road shapes and weather.

Each lookup tries a free online service first (OpenStreetMap Nominatim, OSRM, Open-Meteo), caches the answer,
and falls back to an offline estimate when the service cannot be reached, so the app never stops working.
"""
import datetime as dt
import hashlib
import json
import math
from functools import lru_cache
from typing import Optional, Sequence

import httpx

from . import config
from .models import LatLng
from .store import Store

Matrix = list[list[float]]


def _get(url: str, params: dict | None = None, timeout: float = 15.0):
    if not config.USE_ONLINE_SERVICES:
        return None
    try:
        r = httpx.get(url, params=params, timeout=timeout, headers={"User-Agent": config.USER_AGENT})
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


# ---------------- Places
@lru_cache
def _localities() -> list[dict]:
    return json.loads((config.DATA_DIR / "localities.json").read_text(encoding="utf-8"))["places"]


def locate(text: str, store: Store) -> Optional[LatLng]:
    """Where a typed place is. Known areas first (e.g. "24, 9th Main, Jayanagar" finds Jayanagar), then the map."""
    key = text.strip().lower()
    if not key:
        return None
    for p in sorted(_localities(), key=lambda p: -len(p["name"])):
        if p["name"].lower() in key:
            return (p["lat"], p["lon"])
    cache_key = "place:" + key
    hit = store.cache_get(cache_key)
    if hit:
        return tuple(hit)  # type: ignore[return-value]
    # Try the address in the depot's city first, then as typed (it may name another town); India only.
    found = None
    for q in (f"{text}, {config.CITY}", text):
        found = _get(f"{config.NOMINATIM_URL}/search", {"q": q, "format": "json", "limit": 1, "countrycodes": "in"})
        if found:
            break
    if found:
        pos = (round(float(found[0]["lat"]), 5), round(float(found[0]["lon"]), 5))
        store.cache_put(cache_key, pos)
        return pos
    return None


# ---------------- Travel
def haversine_km(a: LatLng, b: LatLng) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def free_flow(points: Sequence[LatLng], store: Store) -> tuple[Matrix, Matrix]:
    """Driving minutes (no traffic) and km between every pair of points."""
    key = "table:" + hashlib.sha1(json.dumps([list(p) for p in points]).encode()).hexdigest()
    hit = store.cache_get(key)
    if hit:
        return hit[0], hit[1]
    coords = ";".join(f"{lon},{lat}" for lat, lon in points)
    data = _get(f"{config.OSRM_URL}/table/v1/driving/{coords}", {"annotations": "duration,distance"}, timeout=30)
    if data and data.get("code") == "Ok":
        minutes = [[(v or 0) / 60.0 for v in row] for row in data["durations"]]
        km = [[(v or 0) / 1000.0 for v in row] for row in data["distances"]]
        store.cache_put(key, [minutes, km])
        return minutes, km
    km = [[haversine_km(a, b) * config.FALLBACK_ROAD_FACTOR for b in points] for a in points]
    minutes = [[d / config.FALLBACK_SPEED_KMH * 60.0 for d in row] for row in km]
    return minutes, km


@lru_cache
def _factors() -> dict[int, float]:
    raw = json.loads((config.DATA_DIR / "traffic_factors.json").read_text(encoding="utf-8"))["hours"]
    return {int(h): f for h, f in raw.items()}


def traffic_factor(minute_of_day: float) -> float:
    """How much slower than free-flow traffic is at this time (from the paper's Google traffic-aware matrices)."""
    h = minute_of_day / 60.0
    f = _factors()
    return f[6] if h < 8.5 else f[11] if h < 14.5 else f[18]


def road_shape(a: LatLng, b: LatLng, store: Store) -> list[LatLng]:
    """The road path between two points, for drawing on the map. A straight line if the route service is unreachable."""
    key = f"leg:{a[0]:.5f},{a[1]:.5f};{b[0]:.5f},{b[1]:.5f}"
    hit = store.cache_get(key)
    if hit:
        return [tuple(p) for p in hit]  # type: ignore[misc]
    data = _get(f"{config.OSRM_URL}/route/v1/driving/{a[1]},{a[0]};{b[1]},{b[0]}", {"overview": "simplified", "geometries": "geojson"})
    if data and data.get("code") == "Ok":
        path = [(round(y, 5), round(x, 5)) for x, y in data["routes"][0]["geometry"]["coordinates"]]
        store.cache_put(key, path)
        return path
    return [a, b]


# ---------------- Weather
@lru_cache
def _typical() -> dict:
    return json.loads((config.DATA_DIR / "typical_weather.json").read_text(encoding="utf-8"))["by_month"]


def hourly_temperature(position: LatLng, day: dt.date, store: Store) -> list[float]:
    """24 hourly outside temperatures (°C) for the day: today's forecast if reachable, else the typical day for the month."""
    key = f"weather:{position[0]:.2f},{position[1]:.2f}:{day.isoformat()}"
    hit = store.cache_get(key)
    if hit:
        return hit
    data = _get(config.WEATHER_URL, {"latitude": position[0], "longitude": position[1], "hourly": "temperature_2m", "timezone": "Asia/Kolkata",
                                     "start_date": day.isoformat(), "end_date": day.isoformat()})
    temps = (data or {}).get("hourly", {}).get("temperature_2m")
    if temps and len(temps) >= 24:
        store.cache_put(key, temps[:24])
        return temps[:24]
    return _typical()[str(day.month)]
