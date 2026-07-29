"""Ambient temperature from a public weather service.

Uses Open-Meteo, which needs no API key and no account -- consistent with the
project's sensor-free, deployable-anywhere framing: a depot in an emerging market
can run this with a phone and an internet connection, not an IoT retrofit.

Three rules make this safe to depend on:

1. Responses are cached to disk by (lat, lon, date), so repeated runs and repeated
   demo clicks hit the network once.
2. Any failure -- offline, rate limited, DNS blocked -- falls back to a synthetic
   diurnal curve. Nothing in the pipeline can break because a website is down.
3. Benchmarks pass an explicit profile or none at all, so no reported number
   depends on what the weather was the day it was generated.
"""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from ..config import AMBIENT_MEAN_C, AMBIENT_PEAK_HOUR, AMBIENT_SWING_C

CACHE_DIR = Path("data/weather_cache")
ENDPOINT = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_S = 4.0


def synthetic_profile(
    high_c: float = AMBIENT_MEAN_C + AMBIENT_SWING_C,
    low_c: float | None = None,
    peak_hour: float = AMBIENT_PEAK_HOUR,
) -> list[float]:
    """24 hourly temperatures from a daily high and low.

    The operator knows today's forecast high; that is the input worth asking for.
    The shape between high and low is a cosine, which is close enough to a real
    diurnal curve for a decay model whose own coefficients carry more uncertainty.
    """
    if low_c is None:
        low_c = high_c - 2 * AMBIENT_SWING_C
    mean = 0.5 * (high_c + low_c)
    swing = 0.5 * (high_c - low_c)
    return [mean + swing * math.cos(2 * math.pi * (h - peak_hour) / 24.0) for h in range(24)]


def fetch_profile(lat: float, lon: float, use_cache: bool = True) -> tuple[list[float], str]:
    """Today's hourly temperatures for a location.

    Returns (profile, source) where source is 'open-meteo', 'cache', or 'fallback'
    -- the caller shows it, so a reviewer can always tell whether a run used real
    weather or the synthetic curve.
    """
    key = f"{lat:.3f}_{lon:.3f}_{date.today().isoformat()}.json"
    cached = CACHE_DIR / key

    if use_cache and cached.exists():
        try:
            return json.loads(cached.read_text())["temps"], "cache"
        except (OSError, ValueError, KeyError):
            pass  # corrupt cache entry is not worth failing over

    url = (
        f"{ENDPOINT}?latitude={lat:.4f}&longitude={lon:.4f}"
        "&hourly=temperature_2m&forecast_days=1&timezone=auto"
    )
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode())
        temps = [float(t) for t in payload["hourly"]["temperature_2m"][:24]]
        if len(temps) != 24:
            raise ValueError(f"expected 24 hourly values, got {len(temps)}")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        return synthetic_profile(), "fallback"

    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"temps": temps, "fetched": time.time()}))
    except OSError:
        pass  # a read-only filesystem should not break the request

    return temps, "open-meteo"


def describe(profile: list[float]) -> dict:
    """Summary for the operator: what the cargo is up against today."""
    return {
        "high_c": round(max(profile), 1),
        "low_c": round(min(profile), 1),
        "peak_hour": int(max(range(24), key=lambda h: profile[h])),
    }
