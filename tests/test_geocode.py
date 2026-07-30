"""Tests for the geocoding fallback used when a typed city isn't in the
frontend's bundled Indian-city list.

Mirrors weather.py's test posture: the cache path is deterministic and
tested directly; the live network call is not exercised in CI (same
reasoning as the existing weather tests -- see test_core.py for the
project's established pattern of not asserting on live network responses).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from coldchain.data.geocode import geocode  # noqa: E402


def test_geocode_returns_cached_result_without_network(tmp_path, monkeypatch):
    cache_dir = tmp_path / "geocode_cache"
    monkeypatch.setattr("coldchain.data.geocode.CACHE_DIR", cache_dir)
    cache_dir.mkdir(parents=True)
    (cache_dir / "pune.json").write_text(
        json.dumps({"lat": 18.5204, "lon": 73.8567, "display_name": "Pune, India"})
    )
    result, source = geocode("Pune")
    assert source == "cache"
    assert result == {"lat": 18.5204, "lon": 73.8567, "display_name": "Pune, India"}


def test_geocode_cache_key_is_lowercased_and_stripped(tmp_path, monkeypatch):
    cache_dir = tmp_path / "geocode_cache"
    monkeypatch.setattr("coldchain.data.geocode.CACHE_DIR", cache_dir)
    cache_dir.mkdir(parents=True)
    (cache_dir / "pune.json").write_text(
        json.dumps({"lat": 18.5204, "lon": 73.8567, "display_name": "Pune, India"})
    )
    result, source = geocode("  PUNE  ")
    assert source == "cache"
    assert result is not None
