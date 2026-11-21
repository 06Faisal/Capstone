"""Places, travel times, road shapes and weather.

Each lookup tries a free online service first (OpenStreetMap Nominatim, OSRM, Open-Meteo), caches the answer,
and falls back to an offline estimate when the service cannot be reached, so the app never stops working.
"""
import collections
import datetime as dt
import hashlib
import json
import logging
import math
import re
import threading
import time
from functools import lru_cache
from typing import Optional, Sequence

import httpx

from . import config
from .models import LatLng
from .store import Store

log = logging.getLogger("coldchain.geo")

Matrix = list[list[float]]


_calls: collections.deque[float] = collections.deque()
_calls_lock = threading.Lock()


def _within_budget() -> bool:
    """The map, route and weather services are free and shared, so this server never sends them more than
    OUTBOUND_PER_MINUTE requests. Past that, the offline estimates are used until the minute is over."""
    now = time.monotonic()
    with _calls_lock:
        while _calls and now - _calls[0] > 60:
            _calls.popleft()
        if len(_calls) >= config.OUTBOUND_PER_MINUTE:
            return False
        _calls.append(now)
        return True


_nominatim_lock = threading.Lock()
_nominatim_last = 0.0


def _polite(url: str) -> None:
    """OpenStreetMap's place search allows one request a second from a whole application; wait for our turn."""
    global _nominatim_last
    if not url.startswith(config.NOMINATIM_URL):
        return
    with _nominatim_lock:
        wait = _nominatim_last + 1.0 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _nominatim_last = time.monotonic()


def _get(url: str, params: dict | None = None, timeout: float = 8.0):
    if not config.USE_ONLINE_SERVICES or not _within_budget():
        return None
    _polite(url)
    try:
        r = httpx.get(url, params=params, timeout=timeout, headers={"User-Agent": config.USER_AGENT}, follow_redirects=False)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


# ---------------- Places
@lru_cache
def _localities() -> list[dict]:
    return json.loads((config.DATA_DIR / "localities.json").read_text(encoding="utf-8"))["places"]


def _known_area(key: str) -> Optional[LatLng]:
    """The centre of a known area named in the address as a whole word (e.g. "24, 9th Main, Jayanagar" names Jayanagar)."""
    for p in sorted(_localities(), key=lambda p: -len(p["name"])):
        if re.search(rf"(?<![a-z0-9]){re.escape(p['name'].lower())}(?![a-z0-9])", key):
            return (p["lat"], p["lon"])
    return None


def locate(text: str, store: Store) -> Optional[LatLng]:
    """Where a typed place is: found on the map (OpenStreetMap), or, when the map cannot be reached, the centre of a known
    area the address names. The map comes first: the known areas are all in the depot's city, and an address may be elsewhere."""
    key = text.strip().lower()
    if not key:
        return None
    cache_key = "place:" + key
    hit = store.cache_get(cache_key)
    if hit:
        return tuple(hit)  # type: ignore[return-value]
    # In the depot's city first ("MG Road" means the one nearby); an address naming another town finds nothing there
    # and is then looked up as typed. India only.
    found = None
    for q in (f"{text}, {config.CITY}", text):
        found = _get(f"{config.NOMINATIM_URL}/search", {"q": q, "format": "json", "limit": 1, "countrycodes": "in"})
        if found:
            break
    try:
        pos = (round(float(found[0]["lat"]), 5), round(float(found[0]["lon"]), 5))  # type: ignore[index]
        if not (-90 <= pos[0] <= 90 and -180 <= pos[1] <= 180):
            raise ValueError
    except (TypeError, KeyError, IndexError, ValueError):  # no result, or not the answer we expect
        return _known_area(key)
    store.cache_put(cache_key, pos)
    return pos


# ---------------- Travel
def haversine_km(a: LatLng, b: LatLng) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def free_flow(points: Sequence[LatLng], store: Store) -> tuple[Matrix, Matrix]:
    """Driving minutes (no traffic) and km between every pair of points."""
    minutes, km = _road_table(points, store)
    live = store.cache_get(_live_key(_today()))
    if live:  # where Google measured a pair of places today, its time replaces the estimate
        minutes = [[live.get(_pair(a, b), minutes[i][j]) if i != j else 0.0 for j, b in enumerate(points)] for i, a in enumerate(points)]
    return minutes, km


def _road_table(points: Sequence[LatLng], store: Store) -> tuple[Matrix, Matrix]:
    key = "table:" + hashlib.sha1(json.dumps([list(p) for p in points]).encode()).hexdigest()
    hit = store.cache_get(key)
    if hit:
        return hit[0], hit[1]
    n = len(points)
    minutes = [[0.0] * n for _ in range(n)]
    km = [[0.0] * n for _ in range(n)]
    # The route service answers for at most OSRM_MAX_POINTS places at once, so a big day is asked for in blocks:
    # from one group of places to another, each request holding both groups.
    if n == 0:
        return [], []
    size = max(1, config.OSRM_MAX_POINTS // 2) if n > config.OSRM_MAX_POINTS else n
    groups = [list(range(i, min(n, i + size))) for i in range(0, n, size)]
    complete = True
    for src in groups:
        for dst in groups:
            idx = src if src is dst else src + dst
            coords = ";".join(f"{points[i][1]},{points[i][0]}" for i in idx)
            params = {"annotations": "duration,distance"}
            if src is not dst:
                params |= {"sources": ";".join(map(str, range(len(src)))), "destinations": ";".join(map(str, range(len(src), len(idx))))}
            data = _get(f"{config.OSRM_URL}/table/v1/driving/{coords}", params, timeout=30)
            try:
                if not (isinstance(data, dict) and data.get("code") == "Ok"):
                    raise ValueError
                cols = src if src is dst else dst
                for r, i in enumerate(src):
                    for c, j in enumerate(cols):
                        minutes[i][j] = float(data["durations"][r][c] or 0) / 60.0
                        km[i][j] = float(data["distances"][r][c] or 0) / 1000.0
            except (TypeError, KeyError, IndexError, ValueError):  # no answer, or not in the shape we expect
                complete = False
                break
        if not complete:
            break
    if complete:
        store.cache_put(key, [minutes, km])
        return minutes, km
    km = [[haversine_km(a, b) * config.FALLBACK_ROAD_FACTOR for b in points] for a in points]
    minutes = [[d / config.FALLBACK_SPEED_KMH * 60.0 for d in row] for row in km]
    return minutes, km


@lru_cache
def _factors() -> dict[int, float]:
    """The slowdowns for the depot's city (CITY), or the default ones for a city not measured yet."""
    raw = json.loads((config.DATA_DIR / "traffic_factors.json").read_text(encoding="utf-8"))
    hours = raw["cities"].get(config.CITY, raw["default"])["hours"]
    return {int(h): f for h, f in hours.items()}


def traffic_factor(minute_of_day: float) -> float:
    """How much slower than free-flow traffic is at this time (from the paper's Google traffic-aware matrices).
    Night (22:00 to 05:00) has its own, much lighter value."""
    h = (minute_of_day / 60.0) % 24
    f = _factors()
    if (h >= 22 or h < 5) and 0 in f:
        return f[0]
    return f[6] if h < 8.5 else f[11] if h < 14.5 else f[18]


# ---------------- Live traffic (optional, needs GOOGLE_MAPS_SERVER_KEY)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
_today = lambda: dt.datetime.now(IST).date()  # noqa: E731
_live_key = lambda day: f"live-traffic:{day.isoformat()}"  # noqa: E731
_pair = lambda a, b: f"{a[0]:.5f},{a[1]:.5f}>{b[0]:.5f},{b[1]:.5f}"  # noqa: E731


def traffic_source(store: Store) -> str:
    return "live" if store.cache_get(_live_key(_today())) else "typical"


def refresh_live_traffic(points: Sequence[LatLng], store: Store) -> bool:
    """Asks Google for the driving time between every pair of today's places in the traffic of right now, and keeps it for the day.

    Stored as the time the drive would take with no traffic (measured time / the usual slowdown for this hour), so the rest
    of the planner keeps applying its hour-by-hour slowdown on top: each road keeps today's real character all day from one request.
    Costs len(points)^2 elements of the monthly allowance; pairs already measured today are not asked for again.
    Returns False, changing nothing, without a key, when offline, over the allowance, or if Google's answer is unusable.
    """
    if not (config.GOOGLE_MAPS_SERVER_KEY and config.USE_ONLINE_SERVICES) or not 2 <= len(points) <= 100:
        return False
    key = _live_key(_today())
    known: dict = store.cache_get(key) or {}
    points = list(dict.fromkeys(points))
    measured = {place for pair in known for place in pair.split(">")}
    new = [p for p in points if f"{p[0]:.5f},{p[1]:.5f}" not in measured]
    if not new:
        return True
    old = [p for p in points if p not in new]
    # Only what is missing is asked for: from each new place to every place, and from the places already known to the new ones.
    asks = [(new, points), (old, new)] if old else [(points, points)]
    cost = sum(len(o) * len(d) for o, d in asks)
    if not store.spend(f"google-elements:{_today():%Y-%m}", cost, config.GOOGLE_MONTHLY_ELEMENTS):
        log.warning("Google traffic skipped: this month's allowance of %s elements is used up", config.GOOGLE_MONTHLY_ELEMENTS)
        return bool(known)
    now = dt.datetime.now(IST)
    factor_now = traffic_factor(now.hour * 60 + now.minute)
    waypoint = lambda p: {"waypoint": {"location": {"latLng": {"latitude": p[0], "longitude": p[1]}}}}  # noqa: E731
    fresh: dict[str, float] = {}
    try:
        for origins, destinations in asks:
            step = max(1, 625 // len(destinations))  # Google accepts at most 625 elements in one request
            for start in range(0, len(origins), step):
                part = origins[start:start + step]
                if not _within_budget():
                    break
                r = httpx.post(config.GOOGLE_MATRIX_URL, timeout=30, follow_redirects=False,
                               headers={"X-Goog-Api-Key": config.GOOGLE_MAPS_SERVER_KEY, "X-Goog-FieldMask": "originIndex,destinationIndex,duration,condition"},
                               json={"origins": [waypoint(p) for p in part], "destinations": [waypoint(p) for p in destinations], "travelMode": "DRIVE",
                                     "routingPreference": "TRAFFIC_AWARE", "departureTime": (now + dt.timedelta(minutes=2)).isoformat(timespec="seconds")})
                if r.status_code != 200:
                    log.warning("Google traffic request refused with status %s", r.status_code)  # never the answer's text or the key
                    break
                for e in r.json():
                    a, b = part[int(e.get("originIndex", 0))], destinations[int(e.get("destinationIndex", 0))]
                    seconds = float(str(e.get("duration", "")).rstrip("s") or 0)
                    if e.get("condition") == "ROUTE_EXISTS" and a != b and 0 < seconds < 24 * 3600:
                        fresh[_pair(a, b)] = round(seconds / 60.0 / factor_now, 2)
    except (httpx.HTTPError, ValueError, TypeError, IndexError, AttributeError):
        pass  # whatever arrived before the failure is still kept below
    if fresh:
        store.cache_put(key, {**known, **fresh})
    return bool(fresh or known)


def road_shape(a: LatLng, b: LatLng, store: Store) -> list[LatLng]:
    """The road path between two points, for drawing on the map. A straight line if the route service is unreachable."""
    key = f"leg:{a[0]:.5f},{a[1]:.5f};{b[0]:.5f},{b[1]:.5f}"
    hit = store.cache_get(key)
    if hit:
        return [tuple(p) for p in hit]  # type: ignore[misc]
    data = _get(f"{config.OSRM_URL}/route/v1/driving/{a[1]},{a[0]};{b[1]},{b[0]}", {"overview": "simplified", "geometries": "geojson"})
    try:
        if isinstance(data, dict) and data.get("code") == "Ok":
            path = [(round(float(y), 5), round(float(x), 5)) for x, y in data["routes"][0]["geometry"]["coordinates"]]
            if len(path) >= 2:
                store.cache_put(key, path)
                return path
    except (TypeError, KeyError, IndexError, ValueError):
        pass
    return [a, b]


# ---------------- Weather
@lru_cache
def _typical() -> dict:
    return json.loads((config.DATA_DIR / "typical_weather.json").read_text(encoding="utf-8"))["by_month"]


def _weather_key(position: LatLng, day: dt.date) -> str:
    # Today's forecast is asked for again every three hours, so it follows the weather as the day goes on.
    part = f":{dt.datetime.now(IST).hour // 3}" if day == _today() else ""
    return f"weather:{position[0]:.2f},{position[1]:.2f}:{day.isoformat()}{part}"


def weather_source(position: LatLng, day: dt.date, store: Store) -> str:
    return "forecast" if store.cache_get(_weather_key(position, day)) else "typical"


def hourly_temperature(position: LatLng, day: dt.date, store: Store) -> list[float]:
    """24 hourly outside temperatures (°C) for the day: today's forecast if reachable, else the typical day for the month."""
    key = _weather_key(position, day)
    hit = store.cache_get(key)
    if hit:
        return hit
    data = _get(config.WEATHER_URL, {"latitude": position[0], "longitude": position[1], "hourly": "temperature_2m", "timezone": "Asia/Kolkata",
                                     "start_date": day.isoformat(), "end_date": day.isoformat()})
    temps = data.get("hourly", {}).get("temperature_2m") if isinstance(data, dict) and isinstance(data.get("hourly"), dict) else None
    if isinstance(temps, list) and len(temps) >= 24 and all(isinstance(t, (int, float)) for t in temps[:24]):
        store.cache_put(key, temps[:24])
        return temps[:24]
    return _typical()[str(day.month)]
