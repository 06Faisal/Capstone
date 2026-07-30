# Same-destination thermal relaxation + India localization

Date: 2026-07-30
Scope: backend (`src/coldchain/`) + `web/index.html`. Two independent pieces.

## Part A: relax same-destination thermal compatibility

### Problem

Every order line is stored as a separate `Customer` row (`src/coldchain/data/instance.py:19-44`), with multiple lines at one address sharing a `dest_id`. Thermal compatibility (`compatible()`, `decay.py:81-87`) is currently enforced as a **hard constraint** at every call site, including pairs that already share a `dest_id` — meaning a single destination ordering both dairy and bananas is *forced* onto two separate trucks today, even though both items have the exact same arrival time (one stop, one drop-off), so there's no reason co-loading has to be forbidden outright.

### Design

**Relax, don't remove.** For pairs of order lines sharing the same `dest_id`, allow the solver to consider putting them on one truck. Cross-destination incompatible pairs are untouched — still hard-forbidden, since those genuinely have different, unpredictable arrival times and no shared drop-off to bound the exposure.

Applied **identically** to every solver, at every existing enforcement point, to preserve the thesis's benchmark fairness (`[[capstone-coldchain-qubo]]`: "check the change cannot let one solver be scored differently from another"):

1. `src/coldchain/optimize/qubo.py::_add_thermal_compatibility` (line 303-347) — the `clashes` list comprehension (line 328-333) currently pairs every incompatible `(i, j)`. Add a `dest_id` check: skip the pair (no penalty added) when `instance.customers[i].dest_id == instance.customers[j].dest_id and dest_id != ""`.
2. `src/coldchain/optimize/baseline.py` OR-Tools hard constraint (line 126-133) — same skip condition before `solver.Add(...)`. Applies to both `cost` and `spoilage` variants (existing comment at line 121-124 already explains why both get it).
3. `src/coldchain/optimize/baseline.py::nearest_neighbour` (line 171-224) — the `compatible(...)` filters at line 196 and 218 currently block greedy insertion across the board. These need the same same-`dest_id` carve-out: when evaluating whether product `cid` can join a route/vehicle, only treat it as incompatible with existing stops that have a *different* `dest_id`.
4. `src/coldchain/optimize/solve.py` — `_evict_incompatible`, insertion-time legality checks, and `rebalance_horizon()` all call `compatible()` today as a hard gate; each needs the same same-`dest_id` exemption so post-solve repair doesn't undo what the solver was just allowed to build.

**What does NOT change:** the QUBO encoding (`x[i,k,t]`, no new variables), the objective function, `choose_setpoint()`, or `metrics.simulate()`'s scoring logic. `choose_setpoint()` (`decay.py:90-120`) already picks a single compromise setpoint for a mixed load and already handles the conflicting-band case by choosing the least-damaging edge temperature — this is reused as-is. The relaxation only changes what the solver is *allowed to try*; the existing value-weighted spoilage cost already discourages a bad choice without any new hard rule.

### Quality-floor + warning

No existing binary "acceptable quality" threshold exists in the codebase (`control/monitor.py`'s `Thresholds.urgency_cutoff` gates *replanning*, not delivery acceptability — different concept, different scale). This spec introduces one:

- New constant in `config.py`: `QUALITY_WARNING_FLOOR = 0.85` (85%), documented with the same rationale-comment style as every other constant there (a literature-typical "still sellable" cutoff for the product classes already modeled).
- New helper in `decay.py`, next to `quality_at_constant_temp` (line 222-228), inverting the same closed-form linear decay relationship:

  ```python
  def hours_until_floor(product: str, temp_c: float, floor: float, age_at_load_h: float = 0.0) -> float | None:
      """Hours at a fixed temperature before quality drops to `floor`.

      Closed-form inverse of quality_at_constant_temp: quality declines linearly
      in time at a fixed temperature, so this solves for the hour count directly
      instead of searching. Returns None if the product is already below `floor`
      at dispatch (age alone has used up the budget), or if `temp_c` causes no
      decay (rate_k == 0, e.g. exactly at a product's reference temperature with
      no chilling injury -- floor is never crossed).
      """
  ```

  Formula: `limit = decay_limit(product)`; `spent_at_load = k_ref * age_at_load_h`; `budget = limit * (1 - floor) - spent_at_load`. Two distinct return values carry two distinct meanings: `None` means *not applicable* (either `rate_k(product, temp_c) <= 0` — no decay at this temperature, no deadline exists — checked first regardless of `budget`); `0.0` means *applicable but no margin left* (`budget <= 0` — age alone already spent the quality budget before transit even starts). Otherwise return `budget / rate_k(product, temp_c)`.

- Hook in `metrics.py::simulate` (around line 187, right after `rr.setpoint_c` is computed): for each stop whose product's own `setpoint` differs from `rr.setpoint_c` by more than a small epsilon (i.e., riding off its ideal temperature), compute `hours_until_floor(cust.product, rr.setpoint_c, QUALITY_WARNING_FLOOR, cust.age_at_load_h)`. Store as a new optional field on `StopResult`, e.g. `deadline_h: float | None`. This is a per-stop, at-plan-time figure (not dependent on the specific simulated arrival), so it reads as "you have `deadline_h` hours from dispatch to get this item to its stop" — the dispatcher's actual planning constraint, independent of whether the currently-planned route happens to meet it.
- `/api/plan`'s stop schema gains this field (passthrough from `StopResult`); `null`/absent when not applicable (on-band item, or `rate_k == 0`).

### Frontend changes

- `renderPlan()`'s per-stop template (existing `stop-item` markup, `web/index.html`): when a stop's `deadline_h` is present, render a warning line under that stop, e.g. *"Deliver within 2.3h or [product] may drop below quality floor."* Styled with the existing `--accent-amber` warning color (already used for `.warning-box`), not a new color — this is advisory, same visual weight as the current manifest thermal-band notice.
- Manifest's existing "N Separate Compartments / Reefer Trucks Required" box (`splitByTemperature()` / `renderDests()`) currently fires for **any** incompatible products within one destination's line list. Since same-destination incompatible pairs are no longer hard-forbidden, this message is now misleading. Update it to informational framing — e.g. *"Mixed thermal bands at this stop — solver may combine them if quality holds, or split across trucks."* — rather than removing it outright, since it's still useful context that the destination has a non-trivial thermal mix. The frontend's `/api/catalogue` `compatible` dict is unaffected (it's still correct for genuinely incompatible bands; the relaxation is about *where*, not *whether*, bands are incompatible).

### Fairness check (explicit, per thesis constraint)

Before merging: confirm the same-`dest_id` exemption is present in all four call sites listed above (qubo.py, baseline.py x2, solve.py), confirm QUBO variable count is unchanged, confirm `metrics.simulate()` is untouched except for the new optional `deadline_h` field (no change to `spoilage_value`, `total_cost`, or any reported comparison metric), and confirm the same benchmark scenario run before/after only differs in *whether* same-destination mixed loads got combined — never in how any solver is scored.

## Part B: India localization + searchable city input

### Change

- Replace the `dubai` entry in the frontend `CITIES` object (`web/index.html`) with an Indian city as the default hot-climate baseline. Rotterdam and Singapore stay for climate contrast.
- Replace the plain `<select id="city">` with a searchable typeahead: a text `<input>` bound to a `<datalist>` pre-populated with ~40 major Indian cities (metros, state capitals, key logistics hubs) and real coordinates, hardcoded in the frontend (no network needed for the common case).
- Depot placement and the "Live Forecast API" weather path are unaffected by this — `src/coldchain/data/weather.py::fetch_profile` already takes raw `lat`/`lon` and calls Open-Meteo directly; the `CITIES`/typeahead list only ever feeds `depot_lat`/`depot_lon` into the existing `/api/plan` payload, exactly as the current 3-city dropdown does today. No backend change needed for the 40-city list itself.

### Unlisted city: live geocoding fallback

- New backend endpoint, e.g. `GET /api/geocode?q=<name>`, proxying Open-Meteo's free geocoding endpoint (`https://geocoding-api.open-meteo.com/v1/search?name=<name>`) — same keyless vendor already trusted for weather, same project ethos ("sensor-free... deployable anywhere... a phone and an internet connection" per `weather.py`'s module docstring).
- Same safety pattern as `weather.py::fetch_profile`: disk-cache successful lookups by query string (new cache dir, e.g. `data/geocode_cache/`), and on any failure (offline, no match, rate-limited) return a clear "not found" response rather than raising — the frontend then falls back to showing manual latitude/longitude number fields so the user can still proceed offline.
- Frontend flow: user types in the city input; if the typed text doesn't match a `datalist` option on submit/blur, call `/api/geocode?q=<text>`; on success, add it to the in-session city list (so it appears in the datalist for the rest of the session) and set it as the active depot location; on failure, reveal the manual lat/lon fields (hidden by default, same `hidden` attribute pattern already used for `#high-field`).

## Testing

Backend: existing `tests/` suite must still pass unchanged (47/47 currently). Add test cases for:
- `compatible()`-adjacent same-`dest_id` exemption at each of the 4 call sites (a same-destination incompatible pair is now schedulable on one vehicle; a cross-destination incompatible pair is still rejected identically in QUBO, OR-Tools cost, OR-Tools spoilage, and greedy).
- `hours_until_floor()`: known-value checks against `quality_at_constant_temp` (the two must agree: `quality_at_constant_temp(product, temp_c, hours_until_floor(product, temp_c, floor), age) == floor` within tolerance), plus edge cases (`rate_k == 0` → `None`, already-past-floor at dispatch → `0.0`/`None` per the TBD above, to be resolved at implementation time with an explicit test asserting the chosen behavior).
- Geocode endpoint: cache hit, cache miss + live call (can be skipped/mocked in CI the same way weather tests presumably already handle the network dependency — check existing test patterns for `weather.py` and mirror them).

Frontend: manual browser verification (no test harness for `web/index.html`, consistent with the earlier redesign work) — same-destination mixed order combined onto one truck when it's cheaper to do so, warning line appears on the correct stop with a sane hour count, manifest's updated messaging, city typeahead filters correctly, unlisted city triggers geocode lookup and falls back to manual lat/lon on failure.

## Out of scope

- Cross-destination relaxation (any shared truck regardless of destination) — explicitly rejected in favor of the same-destination-only scope.
- A separate truck→destinations summary view — the existing per-truck stop list already answers "which truck goes where."
- Any change to `metrics.simulate()`'s reported cost/spoilage/on-time numbers, or to QUBO energy reporting.
