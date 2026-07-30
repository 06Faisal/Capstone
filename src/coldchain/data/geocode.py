"""City name to coordinates, for a depot location the frontend's bundled
~40-city list doesn't cover.

Uses Open-Meteo's free geocoding endpoint -- the same keyless vendor already
used for weather in this project (see `weather.py`), so no new account and
no new dependency. Same three safety rules as `weather.py::fetch_profile`:

1. Responses are cached to disk by lowercased, stripped city name, so
   repeated lookups of the same name hit the network once.
2. Any failure -- offline, no match, rate limited -- returns `(None, "not_found")`
   rather than raising. The frontend falls back to manual lat/lon entry.
3. This never touches anything a benchmark number depends on -- it is purely
   an operator-input convenience for the real order-book path
   (`api/planner.py`), not the measurement path (`api/server.py`).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CACHE_DIR = Path("data/geocode_cache")
ENDPOINT = "https://geocoding-api.open-meteo.com/v1/search"
TIMEOUT_S = 4.0

_SAFE_KEY = re.compile(r"[^a-z0-9]+")


def _cache_key(name: str) -> str:
    return _SAFE_KEY.sub("_", name.strip().lower()).strip("_") or "unnamed"


def geocode(name: str, use_cache: bool = True) -> tuple[dict | None, str]:
    """Look up a city name. Returns (result, source).

    `result` is `{"lat": float, "lon": float, "display_name": str}` or `None`.
    `source` is `"cache"`, `"open-meteo"`, or `"not_found"` -- the caller
    shows it, same reasoning as weather's source field: a reviewer or
    operator can tell whether a location came from a live lookup or a cache
    hit, and a `"not_found"` response is a normal, expected outcome, not an
    error.
    """
    key = _cache_key(name)
    cached = CACHE_DIR / f"{key}.json"

    if use_cache and cached.exists():
        try:
            return json.loads(cached.read_text()), "cache"
        except (OSError, ValueError):
            pass  # corrupt cache entry is not worth failing over

    url = f"{ENDPOINT}?name={urllib.parse.quote(name.strip())}&count=1&language=en&format=json"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode())
        matches = payload.get("results") or []
        if not matches:
            return None, "not_found"
        top = matches[0]
        result = {
            "lat": float(top["latitude"]),
            "lon": float(top["longitude"]),
            "display_name": ", ".join(
                p for p in (top.get("name"), top.get("admin1"), top.get("country")) if p
            ),
        }
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        return None, "not_found"

    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(result))
    except OSError:
        pass  # a read-only filesystem should not break the request

    return result, "open-meteo"
