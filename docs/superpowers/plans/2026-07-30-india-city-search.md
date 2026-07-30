# India City Search + Geocode Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 3-city dropdown (Dubai/Rotterdam/Singapore) with a
searchable typeahead pre-loaded with ~40 major Indian cities, plus a live
geocoding fallback for anything not in that list, plus a manual lat/lon
fallback if geocoding itself fails.

**Architecture:** Frontend-only for the common case (native HTML `datalist`,
no new dependency) backed by a static coordinate table. A new backend
endpoint proxies Open-Meteo's free geocoding API for the uncommon case,
mirroring the exact caching/fallback pattern `data/weather.py` already uses
for the weather API (same vendor, same "never raise, always degrade"
philosophy).

**Tech Stack:** Vanilla JS (frontend), Python/FastAPI (backend), no new
dependencies — `urllib.request` (stdlib), same as `weather.py`.

## Global Constraints

- No new frontend dependency (native `<datalist>`, no autocomplete library).
- Backend geocoding: keyless Open-Meteo endpoint, disk-cached, never raises
  on failure — same pattern as `src/coldchain/data/weather.py::fetch_profile`.
- `depot_lat`/`depot_lon` are the only depot fields `/api/plan`
  (`src/coldchain/api/planner.py::PlanRequest`) accepts today — this plan
  changes nothing about that request schema; it only changes how the
  frontend arrives at those two numbers before submitting.
- `tests/test_core.py` (currently 47 passing, or 47 + however many Task
  1-6 of the thermal-relaxation plan added) must still fully pass.

---

### Task 1: Backend geocode endpoint

**Files:**
- Create: `src/coldchain/data/geocode.py`
- Modify: `src/coldchain/api/planner.py` (add one new route)
- Test: Create `tests/test_geocode.py`

**Interfaces:**
- Produces: `geocode(name: str, use_cache: bool = True) -> tuple[dict | None, str]`
  where the returned dict (when not `None`) is `{"lat": float, "lon": float, "display_name": str}`
  and the string is the source (`"cache"`, `"open-meteo"`, or `"not_found"`),
  mirroring `weather.py::fetch_profile`'s `(data, source)` return shape.
  Consumed by the new `GET /api/geocode` route in this task.

- [ ] **Step 1: Write the failing test**

Create `tests/test_geocode.py`:

```python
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

from coldchain.data.geocode import CACHE_DIR, geocode  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_cache(tmp_path, monkeypatch):
    monkeypatch.setattr("coldchain.data.geocode.CACHE_DIR", tmp_path / "geocode_cache")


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_geocode.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'coldchain.data.geocode'`

- [ ] **Step 3: Implement `geocode.py`**

Create `src/coldchain/data/geocode.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_geocode.py -v`
Expected: PASS (2 tests, no network required — both use the cache-hit path).

- [ ] **Step 5: Add the API route**

In `src/coldchain/api/planner.py`, add the import at the top (near the
existing `from ..data.weather import ...` line):

```python
from ..data.geocode import geocode
```

Add a new route, near `get_catalogue` (after line 180):

```python
@router.get("/api/geocode")
def geocode_city(q: str) -> dict:
    """Resolve a city name the frontend's bundled list doesn't cover."""
    result, source = geocode(q)
    if result is None:
        raise HTTPException(404, f"could not locate {q!r}")
    return {**result, "source": source}
```

- [ ] **Step 6: Manual API check**

Start `python app.py`, then:
```bash
curl "http://localhost:8000/api/geocode?q=Pune"
```
Expected: JSON with `lat`, `lon`, `display_name`, `source` (either `"cache"`
if already looked up, or `"open-meteo"` on first call — requires internet).
Then:
```bash
curl -i "http://localhost:8000/api/geocode?q=xyzzynotarealplace123"
```
Expected: HTTP 404.

- [ ] **Step 7: Run full backend suite**

Run: `python -m pytest tests -q`
Expected: all tests pass (no regressions; this task only adds files).

- [ ] **Step 8: Commit**

```bash
git add src/coldchain/data/geocode.py src/coldchain/api/planner.py tests/test_geocode.py
git commit -m "feat: add geocoding endpoint for depot locations outside the bundled city list"
```

---

### Task 2: Frontend Indian city table + typeahead input

**Files:**
- Modify: `web/index.html` — the `CITIES` object (line 542-546), the
  `<select id="city">` markup (lines 474-479), `depotLatLon()` (line 610-613),
  the `$('city').onchange` handler (line 912)

**Interfaces:**
- Consumes: nothing new
- Produces: `S.depot = { lat, lon }` (new state field), `CITY_INDEX` (new
  lookup table keyed by lowercased city name), consumed by Task 3 (geocode
  wiring) and Task 4 (manual lat/lon fallback).

- [ ] **Step 1: Replace the `CITIES` object**

In `web/index.html`, replace lines 542-546:

```javascript
const CITIES = {
  dubai:     { lat: 25.2048, lon: 55.2708, label: 'Dubai' },
  rotterdam: { lat: 51.9244, lon: 4.4777,  label: 'Rotterdam' },
  singapore: { lat: 1.3521,  lon: 103.8198, label: 'Singapore' },
};
```

with:

```javascript
const INDIAN_CITIES = [
  ['Mumbai', 19.0760, 72.8777], ['Delhi', 28.7041, 77.1025], ['Bengaluru', 12.9716, 77.5946],
  ['Chennai', 13.0827, 80.2707], ['Kolkata', 22.5726, 88.3639], ['Hyderabad', 17.3850, 78.4867],
  ['Pune', 18.5204, 73.8567], ['Ahmedabad', 23.0225, 72.5714], ['Jaipur', 26.9124, 75.7873],
  ['Lucknow', 26.8467, 80.9462], ['Surat', 21.1702, 72.8311], ['Kanpur', 26.4499, 80.3319],
  ['Nagpur', 21.1458, 79.0882], ['Indore', 22.7196, 75.8577], ['Thane', 19.2183, 72.9781],
  ['Bhopal', 23.2599, 77.4126], ['Visakhapatnam', 17.6868, 83.2185], ['Patna', 25.5941, 85.1376],
  ['Vadodara', 22.3072, 73.1812], ['Ghaziabad', 28.6692, 77.4538], ['Ludhiana', 30.9010, 75.8573],
  ['Agra', 27.1767, 78.0081], ['Nashik', 19.9975, 73.7898], ['Faridabad', 28.4089, 77.3178],
  ['Meerut', 28.9845, 77.7064], ['Rajkot', 22.3039, 70.8022], ['Varanasi', 25.3176, 82.9739],
  ['Srinagar', 34.0837, 74.7973], ['Amritsar', 31.6340, 74.8723], ['Navi Mumbai', 19.0330, 73.0297],
  ['Prayagraj', 25.4358, 81.8463], ['Ranchi', 23.3441, 85.3096], ['Howrah', 22.5958, 88.2636],
  ['Coimbatore', 11.0168, 76.9558], ['Jabalpur', 23.1815, 79.9864], ['Gwalior', 26.2183, 78.1828],
  ['Vijayawada', 16.5062, 80.6480], ['Jodhpur', 26.2389, 73.0243], ['Madurai', 9.9252, 78.1198],
  ['Raipur', 21.2514, 81.6296], ['Kota', 25.2138, 75.8648], ['Guwahati', 26.1445, 91.7362],
  ['Chandigarh', 30.7333, 76.7794], ['Thiruvananthapuram', 8.5241, 76.9366], ['Mysuru', 12.2958, 76.6394],
].map(([name, lat, lon]) => ({ name, lat, lon }));

const OTHER_CITIES = [
  { name: 'Rotterdam', lat: 51.9244, lon: 4.4777 },
  { name: 'Singapore', lat: 1.3521, lon: 103.8198 },
];

const CITY_INDEX = new Map(
  [...INDIAN_CITIES, ...OTHER_CITIES].map(c => [c.name.toLowerCase(), c])
);
```

- [ ] **Step 2: Replace the city `<select>` with a typeahead input**

In `web/index.html`, replace lines 474-479:

```html
    <div class="field">
      <label>Location & Ambient Profile</label>
      <select id="city">
        <option value="dubai" selected>Dubai (Hot Summer Baseline)</option>
        <option value="rotterdam">Rotterdam (Chilled Coastal)</option>
        <option value="singapore">Singapore (Tropical Humid)</option>
      </select>
    </div>
```

with:

```html
    <div class="field">
      <label>Location & Ambient Profile</label>
      <input id="city" list="city-options" value="Mumbai" placeholder="Type a city...">
      <datalist id="city-options"></datalist>
      <div id="city-status" style="font-size:11px; color:var(--ink-muted); margin-top:4px;"></div>
    </div>
    <div class="grid-2 field" id="manual-latlon" hidden>
      <div><label>Latitude</label><input id="manual-lat" type="number" step="0.0001" min="-90" max="90"></div>
      <div><label>Longitude</label><input id="manual-lon" type="number" step="0.0001" min="-180" max="180"></div>
    </div>
```

(`#manual-latlon` is wired in Task 4; it's added here so Task 1's markup
change and Task 4's behavior change land in the same visible block, but it
stays inert — `hidden` — until Task 4 adds the logic that un-hides it.)

- [ ] **Step 3: Populate the datalist and replace `depotLatLon()`**

Find `depotLatLon()` (lines 610-613):

```javascript
function depotLatLon() {
  const c = CITIES[$('city').value] || CITIES.dubai;
  return [c.lat, c.lon];
}
```

Replace with:

```javascript
function depotLatLon() {
  return [S.depot.lat, S.depot.lon];
}

function populateCityDatalist() {
  const list = $('city-options');
  list.innerHTML = [...INDIAN_CITIES, ...OTHER_CITIES]
    .map(c => `<option value="${c.name}">`).join('');
}
```

Add `depot: { lat: 19.0760, lon: 72.8777 }` (Mumbai, matching the input's
default `value="Mumbai"`) to the `S` state object declaration (find
`const S = { dests: [], seq: 1, ... };` near the top of the script and add
`depot` as one more key).

- [ ] **Step 4: Wire the city input to resolve against `CITY_INDEX`**

Replace the existing `$('city').onchange` handler (line 912):

```javascript
$('city').onchange = () => { const [la, lo] = depotLatLon(); map.setView([la, lo], 11); drawPins(); };
```

with a `change`-and-`blur` handler that resolves the typed name (this task
only handles the case where it matches `CITY_INDEX`; Task 3 adds the
geocode-fallback branch):

```javascript
function resolveCityInput() {
  const typed = $('city').value.trim();
  const hit = CITY_INDEX.get(typed.toLowerCase());
  if (hit) {
    S.depot = { lat: hit.lat, lon: hit.lon };
    $('city-status').textContent = '';
    map.setView([hit.lat, hit.lon], 11);
    drawPins();
    return true;
  }
  return false;
}
$('city').addEventListener('change', resolveCityInput);
```

- [ ] **Step 5: Call `populateCityDatalist()` on startup**

Find the `start()` IIFE's body (ends with `initMap(); renderDests();` plus
the load-in animation calls from the earlier redesign work) and add
`populateCityDatalist();` as the first line inside it, before `initMap()`
(the datalist must exist before `initMap()`/`depotLatLon()` run, though
`depotLatLon()` itself no longer reads the datalist directly — this order
just keeps setup steps grouped logically).

- [ ] **Step 6: Manual browser check**

Start `python app.py`, load the page, open the Environment drawer. Confirm
the city field shows "Mumbai" by default and the map is centered there.
Clear the field and type "Chenn" — confirm the datalist suggests "Chennai".
Select it, confirm the map recenters on Chennai. Type "Rotterdam", confirm
it still resolves (still in the list, just not Indian). Run a plan and
confirm `depot_lat`/`depot_lon` sent to `/api/plan` match the selected
city's coordinates (check the Network tab).

- [ ] **Step 7: Commit**

```bash
git add web/index.html
git commit -m "feat: replace city dropdown with searchable Indian-city typeahead"
```

---

### Task 3: Geocode fallback for unlisted cities

**Files:**
- Modify: `web/index.html` — `resolveCityInput()` (from Task 2, Step 4)

**Interfaces:**
- Consumes: `/api/geocode` from Task 1, `CITY_INDEX`/`S.depot` from Task 2
- Produces: nothing new downstream (Task 4 only needs the failure path this
  task defines).

- [ ] **Step 1: Extend `resolveCityInput` to call the geocode endpoint on a miss**

Replace the Task 2 version of `resolveCityInput`/its wiring:

```javascript
function resolveCityInput() {
  const typed = $('city').value.trim();
  const hit = CITY_INDEX.get(typed.toLowerCase());
  if (hit) {
    S.depot = { lat: hit.lat, lon: hit.lon };
    $('city-status').textContent = '';
    $('manual-latlon').hidden = true;
    map.setView([hit.lat, hit.lon], 11);
    drawPins();
    return true;
  }
  return false;
}

async function resolveCityInputWithGeocode() {
  if (resolveCityInput()) return;
  const typed = $('city').value.trim();
  if (!typed) return;
  $('city-status').textContent = 'Looking up...';
  try {
    const hit = await api(`/api/geocode?q=${encodeURIComponent(typed)}`, null, 'GET');
    S.depot = { lat: hit.lat, lon: hit.lon };
    CITY_INDEX.set(typed.toLowerCase(), { name: typed, lat: hit.lat, lon: hit.lon });
    const opt = document.createElement('option');
    opt.value = typed;
    $('city-options').appendChild(opt);
    $('city-status').textContent = `Found: ${hit.display_name} (${hit.source})`;
    $('manual-latlon').hidden = true;
    map.setView([hit.lat, hit.lon], 11);
    drawPins();
  } catch (err) {
    $('city-status').textContent = `Could not find "${typed}" -- enter coordinates manually below.`;
    $('manual-latlon').hidden = false;
  }
}
$('city').addEventListener('change', resolveCityInputWithGeocode);
```

This replaces the `$('city').addEventListener('change', resolveCityInput)`
line Task 2 added — same event, new handler name, so there is exactly one
`change` listener on `#city` after this task (not two stacked ones).

- [ ] **Step 2: Manual browser check**

Start `python app.py` with internet access, open the Environment drawer,
type a real city not in the bundled list (e.g. "Nagercoil") and press Tab or
click elsewhere to fire `change`. Confirm the status line shows "Looking
up..." then "Found: ..." and the map recenters. Type it again — confirm the
second lookup is instant (now in `CITY_INDEX` client-side, no network round
trip needed since Task 2's `resolveCityInput` branch now matches directly).
Type a nonsense string (e.g. "zzqxnotarealcity999") — confirm the status
line shows the "Could not find" message and the manual lat/lon fields
un-hide (Task 4 wires what happens when you actually fill those in).

- [ ] **Step 3: Commit**

```bash
git add web/index.html
git commit -m "feat: fall back to live geocoding when a typed city isn't in the bundled list"
```

---

### Task 4: Manual lat/lon fallback

**Files:**
- Modify: `web/index.html` — add input listeners for `#manual-lat`/`#manual-lon`

**Interfaces:**
- Consumes: `#manual-lat`/`#manual-lon` markup from Task 2, `S.depot` state
- Produces: nothing further downstream; this is the last task.

- [ ] **Step 1: Wire the manual fields to `S.depot`**

Add, near the other field wiring in the script (alongside
`$('depot-name').oninput = drawPins;`):

```javascript
function manualLatLonInput() {
  const lat = +$('manual-lat').value, lon = +$('manual-lon').value;
  if (Number.isNaN(lat) || Number.isNaN(lon)) return;
  S.depot = { lat, lon };
  map.setView([lat, lon], 11);
  drawPins();
}
$('manual-lat').addEventListener('input', manualLatLonInput);
$('manual-lon').addEventListener('input', manualLatLonInput);
```

- [ ] **Step 2: Manual browser check**

Repeat Task 3 Step 2's "nonsense city" flow, then type real coordinates into
the now-visible latitude/longitude fields (e.g. `28.6139`, `77.2090` for New
Delhi). Confirm the map recenters as you type, and running a plan afterward
sends those exact coordinates as `depot_lat`/`depot_lon` (check the Network
tab).

- [ ] **Step 3: Commit**

```bash
git add web/index.html
git commit -m "feat: wire manual lat/lon fields as the final depot-location fallback"
```

---

### Task 5: Full regression pass

**Files:** none (verification only)

- [ ] **Step 1: Run the full backend test suite**

Run: `python -m pytest tests -q`
Expected: all tests pass (pre-existing count plus Task 1's 2 new geocode tests).

- [ ] **Step 2: Full manual walkthrough, fresh page load**

Start `python app.py`, load the page fresh. Confirm: default city is Mumbai,
map centered there. Type a bundled Indian city, confirm instant resolve.
Type an unbundled real city, confirm geocode lookup resolves it. Type a
nonsense string, confirm manual lat/lon fallback appears and works. Load a
sample shift and run a plan from each of these three depot-location states,
confirming `/api/plan` succeeds each time with the expected coordinates.

- [ ] **Step 3: No commit needed**

Verification-only; nothing to commit if Steps 1-2 pass cleanly.
