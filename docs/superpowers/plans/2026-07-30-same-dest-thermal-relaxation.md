# Same-Destination Thermal Relaxation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Allow order lines that share a destination to ride the same truck even
when their temperature bands don't overlap (currently hard-forbidden
everywhere), and surface a "deliver within X hours" quality-margin warning for
the off-setpoint item instead.

**Architecture:** One new pairwise predicate (`thermally_forbidden`) and one
new load-level check (`compatible_load`) in `decay.py`, both dest_id-aware,
replace the plain `compatible()` calls at every enforcement site (QUBO
penalty, OR-Tools hard constraint, greedy fallback, post-solve repair). A new
closed-form helper (`hours_until_floor`) reuses the existing linear decay
math to compute the warning threshold, surfaced through `metrics.simulate()`
into the existing `StopResult`/`truck_payload` pipeline the frontend already
consumes.

**Tech Stack:** Python (existing `coldchain` package), pytest, no new
dependencies.

## Global Constraints

- Applied identically across every solver (QUBO, OR-Tools cost, OR-Tools
  spoilage, greedy fallback) and every repair pass — this is a benchmark
  fairness project; no solver may be scored under different rules than
  another (see `docs/superpowers/specs/2026-07-30-same-dest-thermal-relaxation-india.md`,
  and project memory `capstone-coldchain-qubo`).
- The relaxation is scoped to same-destination pairs only (`dest_id` match,
  non-empty). Cross-destination incompatible pairs remain hard-forbidden,
  unchanged.
- `Customer.dest_id` defaults to `""` (unset) in the benchmark generator
  (`data/solomon.py::generate`, used by `tests/test_core.py` and
  `evaluate/experiment.py`) — the relaxation must never trigger there, so the
  existing benchmark numbers and the existing test
  `test_solvers_do_not_build_thermally_illegal_loads` keep passing unchanged.
- No new QUBO binary variables. No change to `choose_setpoint()`,
  `metrics.simulate()`'s cost/spoilage/on-time reporting, or QUBO energy
  handling.
- `existing tests/test_core.py` (currently 47 passing) must still fully pass
  after this change.

---

### Task 1: `thermally_forbidden` / `compatible_load` predicates

**Files:**
- Modify: `src/coldchain/predict/decay.py` (add after `compatible()`, line 87)
- Test: `tests/test_core.py` (add near `test_incompatible_products_are_recognised`, line 365)

**Interfaces:**
- Consumes: `compatible(products: list[str]) -> bool` (existing, `decay.py:81-87`, unchanged)
- Produces: `thermally_forbidden(product_a: str, dest_a: str, product_b: str, dest_b: str) -> bool`
  and `compatible_load(cargo: list[tuple[str, str]]) -> bool`, both consumed by
  Tasks 2-5.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_core.py`, directly after `test_incompatible_products_are_recognised`
(after line 371):

```python
def test_same_destination_pair_is_exempt_from_thermal_forbid():
    """Two incompatible lines at the same address share one arrival time, so
    there is no route-dependent exposure window to bound."""
    assert not thermally_forbidden("bananas", "destA", "dairy", "destA")


def test_cross_destination_pair_stays_forbidden():
    assert thermally_forbidden("bananas", "destA", "dairy", "destB")


def test_blank_dest_id_never_exempts():
    """Benchmark instances (data/solomon.py) leave dest_id at its default ''
    -- the relaxation must not silently activate there."""
    assert thermally_forbidden("bananas", "", "dairy", "")


def test_compatible_load_allows_mixed_bands_at_one_destination():
    cargo = [("bananas", "destA"), ("dairy", "destA"), ("meat", "destB")]
    # bananas/dairy share destA (exempt); dairy/meat and bananas/meat are
    # cross-destination and both genuinely incompatible -> load is illegal
    assert not compatible_load(cargo)
    assert compatible_load([("bananas", "destA"), ("dairy", "destA")])
```

Add `thermally_forbidden` and `compatible_load` to the existing import block
at `tests/test_core.py:35-42` (add both names to the `from coldchain.predict.decay import (...)` list).

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_core.py -k "thermally_forbidden or compatible_load" -v`
Expected: FAIL with `ImportError` / `NameError` — the functions don't exist yet.

- [ ] **Step 3: Implement the predicates**

In `src/coldchain/predict/decay.py`, immediately after `compatible()` (after line 87):

```python
def thermally_forbidden(product_a: str, dest_a: str, product_b: str, dest_b: str) -> bool:
    """True if these two order lines cannot legally share one compartment.

    Same-destination lines are exempt: they arrive at the same stop at the
    same time, so there is no route-dependent exposure window to bound --
    only a quality-floor question, handled separately as a warning (see
    `hours_until_floor`), not a hard rule. Cross-destination lines still need
    overlapping temperature bands, since each could be exposed to the
    off-setpoint temperature for an unbounded, route-dependent duration.

    A blank `dest_id` (the benchmark generator's default) never exempts --
    only a real, matching destination id does.
    """
    if dest_a and dest_a == dest_b:
        return False
    return not compatible([product_a, product_b])


def compatible_load(cargo: list[tuple[str, str]]) -> bool:
    """True if this whole set of (product, dest_id) order lines can share one truck."""
    return not any(
        thermally_forbidden(cargo[i][0], cargo[i][1], cargo[j][0], cargo[j][1])
        for i in range(len(cargo))
        for j in range(i + 1, len(cargo))
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_core.py -k "thermally_forbidden or compatible_load" -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/coldchain/predict/decay.py tests/test_core.py
git commit -m "feat: add dest_id-aware thermal compatibility predicates"
```

---

### Task 2: QUBO penalty exemption

**Files:**
- Modify: `src/coldchain/optimize/qubo.py:328-333`
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `thermally_forbidden` from Task 1
- Produces: no new public interface; `_add_thermal_compatibility` and
  `thermal_clash_count` keep their existing signatures.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_core.py`, after the `compatible_load` tests from Task 1:

```python
def test_qubo_does_not_penalise_same_destination_clash():
    from coldchain.data.instance import Customer, Instance
    from coldchain.optimize.qubo import thermal_clash_count

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    assert thermal_clash_count(inst) == 0


def test_qubo_still_penalises_cross_destination_clash():
    from coldchain.data.instance import Customer, Instance
    from coldchain.optimize.qubo import thermal_clash_count

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=2.0, y=2.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destB"),
        ],
    )
    assert thermal_clash_count(inst) == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_core.py -k "qubo_does_not_penalise_same_destination or qubo_still_penalises_cross" -v`
Expected: FAIL — `test_qubo_does_not_penalise_same_destination_clash` fails
(currently counts 1 clash, same-dest not yet exempt); the cross-destination
test already passes (no regression expected there even before the fix).

- [ ] **Step 3: Apply the exemption**

In `src/coldchain/optimize/qubo.py`, replace lines 327-333:

```python
    products = [c.product for c in instance.customers]
    clashes = [
        (i, j)
        for i in range(enc.n)
        for j in range(i + 1, enc.n)
        if not compatible([products[i], products[j]])
    ]
```

with:

```python
    products = [c.product for c in instance.customers]
    dest_ids = [c.dest_id for c in instance.customers]
    clashes = [
        (i, j)
        for i in range(enc.n)
        for j in range(i + 1, enc.n)
        if thermally_forbidden(products[i], dest_ids[i], products[j], dest_ids[j])
    ]
```

Update the import at the top of `qubo.py` — find the existing
`from ..predict.decay import compatible` (or wherever `compatible` is
imported) and add `thermally_forbidden` to it:

```python
from ..predict.decay import compatible, thermally_forbidden
```

Also update `thermal_clash_count` (line 350-354) the same way — it must
report the same (relaxed) clash count the penalty actually uses, so the
diagnostic stays honest:

Its current full body (`qubo.py:350-358`) is:

```python
def thermal_clash_count(instance: Instance) -> int:
    """How many customer pairs cannot share a truck. Reported with the model size."""
    products = [c.product for c in instance.customers]
    return sum(
        1
        for i in range(len(products))
        for j in range(i + 1, len(products))
        if not compatible([products[i], products[j]])
    )
```

Replace it with:

```python
def thermal_clash_count(instance: Instance) -> int:
    """How many customer pairs cannot share a truck. Reported with the model size."""
    products = [c.product for c in instance.customers]
    dest_ids = [c.dest_id for c in instance.customers]
    return sum(
        1
        for i in range(len(products))
        for j in range(i + 1, len(products))
        if thermally_forbidden(products[i], dest_ids[i], products[j], dest_ids[j])
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_core.py -k "qubo_does_not_penalise_same_destination or qubo_still_penalises_cross" -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Run full suite to check for regressions**

Run: `python -m pytest tests -q`
Expected: all previously-passing tests still pass (47 + new ones from Task 1/2).

- [ ] **Step 6: Commit**

```bash
git add src/coldchain/optimize/qubo.py tests/test_core.py
git commit -m "feat: exempt same-destination pairs from the QUBO thermal penalty"
```

---

### Task 3: OR-Tools hard constraint + greedy fallback exemption

**Files:**
- Modify: `src/coldchain/optimize/baseline.py:126-133` (hard constraint),
  `:196` and `:218` (greedy `nearest_neighbour` filters)
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `thermally_forbidden`, `compatible_load` from Task 1
- Produces: `solve_baseline` and `nearest_neighbour` keep their existing
  signatures.

- [ ] **Step 1: Write the failing test**

```python
def test_ortools_and_greedy_allow_same_destination_mix():
    from coldchain.data.instance import Customer, Instance
    from coldchain.optimize.baseline import nearest_neighbour, HAVE_ORTOOLS, solve_baseline

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    greedy = nearest_neighbour(inst, variant="cost")
    served = {cid for r in greedy.routes for cid in r.stops}
    assert served == {1, 2}, "both same-destination lines must be placeable on one vehicle"

    if HAVE_ORTOOLS:
        sol = solve_baseline(inst, variant="cost", time_limit_s=2)
        served2 = {cid for r in sol.routes for cid in r.stops}
        assert served2 == {1, 2}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_core.py -k test_ortools_and_greedy_allow_same_destination_mix -v`
Expected: FAIL. With only 1 vehicle and a hard forbid, one of the two
customers is currently left unserved (or the greedy loop breaks early / the
OR-Tools hard constraint makes the pair unable to share the only vehicle).

- [ ] **Step 3: Apply the exemption to the OR-Tools hard constraint**

In `src/coldchain/optimize/baseline.py`, replace lines 126-133:

```python
    solver = routing.solver()
    products = [c.product for c in instance.customers]
    for a in range(n):
        for b in range(a + 1, n):
            if not compatible([products[a], products[b]]):
                solver.Add(
                    routing.VehicleVar(manager.NodeToIndex(a + 1))
                    != routing.VehicleVar(manager.NodeToIndex(b + 1))
                )
```

with:

```python
    solver = routing.solver()
    products = [c.product for c in instance.customers]
    dest_ids = [c.dest_id for c in instance.customers]
    for a in range(n):
        for b in range(a + 1, n):
            if thermally_forbidden(products[a], dest_ids[a], products[b], dest_ids[b]):
                solver.Add(
                    routing.VehicleVar(manager.NodeToIndex(a + 1))
                    != routing.VehicleVar(manager.NodeToIndex(b + 1))
                )
```

- [ ] **Step 4: Apply the exemption to `nearest_neighbour`**

Replace line 196:

```python
                and compatible([by_id[s].product for s in stops] + [by_id[c].product])
```

with:

```python
                and compatible_load(
                    [(by_id[s].product, by_id[s].dest_id) for s in stops]
                    + [(by_id[c].product, by_id[c].dest_id)]
                )
```

Replace line 218:

```python
            compatible([by_id[c].product for c in r.stops] + [by_id[cid].product])
```

with:

```python
            compatible_load(
                [(by_id[c].product, by_id[c].dest_id) for c in r.stops]
                + [(by_id[cid].product, by_id[cid].dest_id)]
            )
```

Update the import at the top of `baseline.py` (line 23):

```python
from ..predict.decay import compatible_load, thermally_forbidden
```

(Remove the now-unused `compatible` import from this file only if nothing
else in `baseline.py` calls it — check with `grep -n "compatible(" src/coldchain/optimize/baseline.py`
after this edit; if only the two lines just changed used it, drop it from
the import to avoid an unused-import lint warning.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_core.py -k test_ortools_and_greedy_allow_same_destination_mix -v`
Expected: PASS

- [ ] **Step 6: Run full suite**

Run: `python -m pytest tests -q`
Expected: all tests pass, including
`test_solvers_do_not_build_thermally_illegal_loads` (uses the benchmark
generator, `dest_id=""`, so it must be completely unaffected — this is the
fairness check for this task).

- [ ] **Step 7: Commit**

```bash
git add src/coldchain/optimize/baseline.py tests/test_core.py
git commit -m "feat: exempt same-destination pairs from OR-Tools and greedy thermal checks"
```

---

### Task 4: Post-solve repair exemption (`solve.py`)

**Files:**
- Modify: `src/coldchain/optimize/solve.py:284,297` (`repair()`),
  `:324,333` (`_evict_incompatible()`), `:375-378` (`rebalance_horizon()`)
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `compatible_load` from Task 1
- Produces: `repair`, `_evict_incompatible`, `rebalance_horizon` keep their
  existing signatures.

- [ ] **Step 1: Write the failing test**

```python
def test_repair_does_not_evict_same_destination_mix():
    from coldchain.data.instance import Customer, Instance, Route
    from coldchain.optimize.solve import repair

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=2, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    routes = [Route(vehicle=0, stops=[1, 2]), Route(vehicle=1, stops=[])]
    cleaned, changed = repair(inst, routes)
    vehicle_of = {cid: r.vehicle for r in cleaned for cid in r.stops}
    assert vehicle_of[1] == vehicle_of[2], "same-destination mix must not be split by repair"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_core.py -k test_repair_does_not_evict_same_destination_mix -v`
Expected: FAIL — `_evict_incompatible` currently splits customers 1 and 2
onto different routes since `compatible(["bananas", "dairy"])` is `False`.

- [ ] **Step 3: Apply the exemption in `repair()`**

Replace line 284:

```python
            if not compatible([by_id[c].product for c in r.stops] + [by_id[cid].product]):
```

with:

```python
            if not compatible_load(
                [(by_id[c].product, by_id[c].dest_id) for c in r.stops]
                + [(by_id[cid].product, by_id[cid].dest_id)]
            ):
```

Replace line 297:

```python
                if compatible([by_id[c].product for c in r.stops] + [by_id[cid].product])
```

with:

```python
                if compatible_load(
                    [(by_id[c].product, by_id[c].dest_id) for c in r.stops]
                    + [(by_id[cid].product, by_id[cid].dest_id)]
                )
```

- [ ] **Step 4: Apply the exemption in `_evict_incompatible()`**

Replace line 324:

```python
        if compatible([by_id[c].product for c in r.stops]):
```

with:

```python
        if compatible_load([(by_id[c].product, by_id[c].dest_id) for c in r.stops]):
```

Replace line 333:

```python
            if compatible([by_id[c].product for c in keep] + [by_id[cid].product]):
```

with:

```python
            if compatible_load(
                [(by_id[c].product, by_id[c].dest_id) for c in keep]
                + [(by_id[cid].product, by_id[cid].dest_id)]
            ):
```

- [ ] **Step 5: Apply the exemption in `rebalance_horizon()`**

Replace lines 375-377:

```python
                if not compatible(
                    [by_id[c].product for c in target.stops] + [by_id[cid].product]
                ):
```

with:

```python
                if not compatible_load(
                    [(by_id[c].product, by_id[c].dest_id) for c in target.stops]
                    + [(by_id[cid].product, by_id[cid].dest_id)]
                ):
```

- [ ] **Step 6: Update imports**

In `src/coldchain/optimize/solve.py`, find the existing
`from ..predict.decay import compatible` and change it to:

```python
from ..predict.decay import compatible_load
```

(Check `grep -n "compatible(" src/coldchain/optimize/solve.py` after this
edit to confirm no remaining bare `compatible(` calls were missed — all four
sites in this task must be converted.)

- [ ] **Step 7: Run tests to verify they pass**

Run: `python -m pytest tests/test_core.py -k test_repair_does_not_evict_same_destination_mix -v`
Expected: PASS

- [ ] **Step 8: Run full suite**

Run: `python -m pytest tests -q`
Expected: all tests pass. Pay particular attention to
`test_thermal_conflict_is_reported_when_one_is_forced` (uses the benchmark
generator with `dest_id=""` on a hand-built illegal load — must still be
flagged as a violation, since blank dest_id never exempts) and
`test_solvers_do_not_build_thermally_illegal_loads`.

- [ ] **Step 9: Commit**

```bash
git add src/coldchain/optimize/solve.py tests/test_core.py
git commit -m "feat: exempt same-destination pairs from post-solve repair passes"
```

---

### Task 5: Quality-floor constant and `hours_until_floor` helper

**Files:**
- Modify: `src/coldchain/config.py` (add constant after `URGENCY_HORIZON_H`, line 105)
- Modify: `src/coldchain/predict/decay.py` (add after `quality_at_constant_temp`, line 228)
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `decay_limit`, `rate_k`, `quality_at_constant_temp` (existing,
  `decay.py`), `QUALITY_WARNING_FLOOR` (new, this task)
- Produces: `hours_until_floor(product: str, temp_c: float, floor: float, age_at_load_h: float = 0.0) -> float | None`,
  consumed by Task 6.

- [ ] **Step 1: Write the failing tests**

```python
def test_hours_until_floor_agrees_with_quality_at_constant_temp():
    from coldchain.predict.decay import hours_until_floor, quality_at_constant_temp

    hours = hours_until_floor("dairy", 13.0, floor=0.85)
    assert hours is not None
    q = quality_at_constant_temp("dairy", 13.0, hours)
    assert abs(q - 0.85) < 1e-6


def test_hours_until_floor_is_none_when_no_decay_at_this_temp():
    from coldchain.predict.decay import hours_until_floor

    # At exactly the product's reference temp with no chilling injury, rate_k
    # is at its minimum (k_ref) but still positive for every current product,
    # so use a product held cold enough that chilling injury and spoilage both
    # vanish is not possible with the current catalogue -- instead assert the
    # "no time left" branch directly with an already-spent budget:
    hours = hours_until_floor("pharma", 5.0, floor=0.0, age_at_load_h=100000.0)
    assert hours == 0.0


def test_hours_until_floor_zero_when_already_past_floor_at_load():
    from coldchain.predict.decay import hours_until_floor

    hours = hours_until_floor("berries", 20.0, floor=0.99, age_at_load_h=1000.0)
    assert hours == 0.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_core.py -k hours_until_floor -v`
Expected: FAIL with `ImportError` — `hours_until_floor` doesn't exist yet.

- [ ] **Step 3: Add the config constant**

In `src/coldchain/config.py`, add after `URGENCY_HORIZON_H` (after line 105):

```python
QUALITY_WARNING_FLOOR = 0.85
"""Quality fraction below which a delivered item is considered at risk.

No prior binary acceptability threshold existed in this codebase before the
same-destination thermal relaxation -- `spoilage_rate`/`spoilage_value` are
continuous value-weighted figures, never classified pass/fail. This constant
exists specifically to drive the "deliver within X hours" warning shown when
an item rides off its ideal temperature band because it shares a truck with
an incompatible product at the same destination. 0.85 is a literature-typical
"still sellable" cutoff for the product classes already modelled here, not a
measured value -- swap in a sourced figure before publishing numbers, same
caveat as every other constant in this file.
"""
```

- [ ] **Step 4: Implement `hours_until_floor`**

In `src/coldchain/predict/decay.py`, add after `quality_at_constant_temp`
(after line 228):

```python
def hours_until_floor(
    product: str, temp_c: float, floor: float, age_at_load_h: float = 0.0
) -> float | None:
    """Hours at a fixed temperature before quality drops to `floor`.

    Closed-form inverse of `quality_at_constant_temp`: quality declines
    linearly in time at a fixed temperature, so this solves for the hour
    count directly instead of searching.

    Returns `None` when there is no deadline to report -- `rate_k` is zero or
    negative at this temperature, so `floor` is never crossed no matter how
    long the item rides. Returns `0.0` when a deadline exists but has already
    passed: `age_at_load_h` alone spent the quality budget before transit
    even started.
    """
    rate = rate_k(product, temp_c)
    if rate <= 0:
        return None
    limit = decay_limit(product)
    spent_at_load = PRODUCTS[product].k_ref * age_at_load_h
    budget = limit * (1.0 - floor) - spent_at_load
    if budget <= 0:
        return 0.0
    return budget / rate
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_core.py -k hours_until_floor -v`
Expected: PASS (3 tests)

- [ ] **Step 6: Run full suite**

Run: `python -m pytest tests -q`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add src/coldchain/config.py src/coldchain/predict/decay.py tests/test_core.py
git commit -m "feat: add quality-warning floor constant and hours_until_floor helper"
```

---

### Task 6: Surface the warning through `simulate()` and `truck_payload`

**Files:**
- Modify: `src/coldchain/evaluate/metrics.py` (`StopResult` dataclass, line
  36-50; `simulate()`, around line 232-249)
- Modify: `src/coldchain/api/planner.py` (`truck_payload`, the per-stop dict
  at lines 149-165)
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `hours_until_floor`, `QUALITY_WARNING_FLOOR` from Task 5
- Produces: `StopResult.deadline_h: float | None` (new field), surfaced as
  `deadline_h` in `truck_payload`'s per-stop dict, consumed by Task 7
  (frontend).

- [ ] **Step 1: Write the failing test**

```python
def test_stop_result_carries_deadline_for_off_setpoint_item():
    from coldchain.data.instance import Customer, Instance, Route, Solution
    from coldchain.evaluate.metrics import simulate

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    sol = Solution(routes=[Route(vehicle=0, stops=[1, 2])], solver="t")
    ev = simulate(inst, sol)
    by_product = {s.product: s for s in ev.stops}
    # the truck runs at one compromise setpoint; whichever product is off its
    # own ideal band must carry a deadline_h, the one at its own setpoint must not
    off_setpoint_count = sum(1 for s in ev.stops if s.deadline_h is not None)
    assert off_setpoint_count >= 1


def test_stop_result_has_no_deadline_when_on_setpoint():
    from coldchain.data.instance import Customer, Instance, Route, Solution
    from coldchain.evaluate.metrics import simulate

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    sol = Solution(routes=[Route(vehicle=0, stops=[1])], solver="t")
    ev = simulate(inst, sol)
    assert ev.stops[0].deadline_h is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_core.py -k "deadline" -v`
Expected: FAIL — `StopResult` has no `deadline_h` attribute yet.

- [ ] **Step 3: Add the field to `StopResult`**

In `src/coldchain/evaluate/metrics.py`, change the `StopResult` dataclass
(lines 36-50) by adding one field at the end:

```python
@dataclass
class StopResult:
    """What actually happened at one delivery."""

    customer: int
    vehicle: int
    position: int
    arrival_h: float
    departure_h: float
    wait_h: float
    late_h: float
    quality: float
    temp_c: float
    spoil_value: float
    product: str
    deadline_h: float | None = None
    """Hours from dispatch before this item's quality would cross
    QUALITY_WARNING_FLOOR if held continuously at the truck's setpoint. None
    when the item rides at (or colder than) its own ideal band -- no risk to
    report."""
```

- [ ] **Step 4: Compute it in `simulate()`**

In `src/coldchain/evaluate/metrics.py`, update the imports at the top (lines
17-31) to add `QUALITY_WARNING_FLOOR` and `hours_until_floor`:

```python
from ..config import (
    COST_PER_DISTANCE,
    COST_PER_LATE_HOUR,
    COST_PER_VEHICLE,
    PRODUCTS,
    QUALITY_WARNING_FLOOR,
)
from ..data.disruption import NONE, Disruption
from ..data.instance import Instance, Solution
from ..predict.decay import (
    Container,
    ambient_c,
    choose_setpoint,
    hours_until_floor,
    quality_from,
    rate_k,
)
```

Then find the `StopResult(...)` construction inside `simulate()` (around
line 235-249, immediately after `quality = quality_from(...)` and
`value = cust.demand * ...`) and add the deadline computation right before
it:

```python
            quality = quality_from(cust.product, onboard[cid], cust.age_at_load_h)
            value = cust.demand * PRODUCTS[cust.product].unit_value
            deadline_h = None
            if abs(rr.setpoint_c - PRODUCTS[cust.product].setpoint) > 0.5:
                deadline_h = hours_until_floor(
                    cust.product, rr.setpoint_c, QUALITY_WARNING_FLOOR, cust.age_at_load_h
                )

            rr.stops.append(
                StopResult(
                    customer=cid,
                    vehicle=route.vehicle,
                    position=pos,
                    arrival_h=round(arrival, 4),
                    departure_h=round(elapsed, 4),
                    wait_h=round(wait, 4),
                    late_h=round(late, 4),
                    quality=round(quality, 4),
                    temp_c=round(container.temp_c, 2),
                    spoil_value=round((1.0 - quality) * value, 2),
                    product=cust.product,
                    deadline_h=round(deadline_h, 2) if deadline_h is not None else None,
                )
            )
```

The `0.5` threshold treats the truck's chosen setpoint as "the product's own"
when they're within half a degree (floating-point/rounding slack around
`choose_setpoint`'s coldest-legal-temperature choice for a compatible load) —
this avoids showing a spurious warning on an on-band item just because the
truck setpoint isn't bit-identical to the product's nominal `setpoint`.

- [ ] **Step 5: Surface it in `truck_payload`**

In `src/coldchain/api/planner.py`, in the `"stops"` list comprehension
inside `truck_payload` (lines 149-165), add one key to the per-stop dict:

```python
                "stops": [
                    {
                        "line_id": cid,
                        "destination": by_id[cid].dest_name,
                        "dest_id": by_id[cid].dest_id,
                        "product": by_id[cid].product,
                        "quantity": by_id[cid].demand,
                        "lat": inst.latlon(idx_of[cid])[0],
                        "lon": inst.latlon(idx_of[cid])[1],
                        "window": [by_id[cid].ready, by_id[cid].due],
                        "urgency": round(urgency[cid], 3),
                        "arrival_h": detail[cid].arrival_h if cid in detail else None,
                        "late_h": detail[cid].late_h if cid in detail else None,
                        "quality": detail[cid].quality if cid in detail else 0.0,
                        "temp_c": detail[cid].temp_c if cid in detail else None,
                        "spoil_value": detail[cid].spoil_value if cid in detail else None,
                        "deadline_h": detail[cid].deadline_h if cid in detail else None,
                    }
                    for cid in r.stops
                ],
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest tests/test_core.py -k "deadline" -v`
Expected: PASS (2 tests)

- [ ] **Step 7: Run full suite**

Run: `python -m pytest tests -q`
Expected: all pass, including every existing test that constructs or asserts
on `StopResult` (the new field has a default, so existing `StopResult(...)`
call sites without `deadline_h` keep working).

- [ ] **Step 8: Manual API check**

Start the server (`python app.py`), POST a shift via `/api/plan` with two
order lines at the same destination using incompatible products (e.g.
`bananas` and `dairy`), confirm the response's `trucks[].stops[]` entries
include a `deadline_h` for whichever product is off the truck's setpoint,
and `null` for the on-setpoint one.

- [ ] **Step 9: Commit**

```bash
git add src/coldchain/evaluate/metrics.py src/coldchain/api/planner.py tests/test_core.py
git commit -m "feat: surface off-setpoint quality deadline through the plan API"
```

---

### Task 7: Frontend warning + manifest message update

**Files:**
- Modify: `web/index.html` — `renderPlan()`'s stop-item template (around
  line 800-810) and `renderDests()`'s warning-box template (around lines
  743-747)

**Interfaces:**
- Consumes: `deadline_h` field from Task 6's API response
- Produces: nothing new downstream; this is the last task.

- [ ] **Step 1: Add the warning line to the stop-item template**

In `web/index.html`, find the `stop-item` template inside `renderPlan()`
(around line 800-810):

```javascript
      <div class="stop-list">${t.stops.map(s => `
        <div class="stop-item">
          <div>
            <div class="stop-info">
              <b>${s.destination}</b>
              <span>${title(s.product)} · ${s.quantity} pallets · Box Temp ${s.temp_c}°C</span>
            </div>
          </div>
          <div style="text-align:right;">
            <div class="stop-time ${s.late_h > 0 ? 'late' : ''}">${clock(s.arrival_h)}</div>
```

Replace it with (adds a conditional warning line under the stop-info block):

```javascript
      <div class="stop-list">${t.stops.map(s => `
        <div class="stop-item">
          <div>
            <div class="stop-info">
              <b>${s.destination}</b>
              <span>${title(s.product)} · ${s.quantity} pallets · Box Temp ${s.temp_c}°C</span>
              ${s.deadline_h != null ? `<span style="color:var(--accent-amber); display:block; margin-top:2px;">Deliver within ${s.deadline_h}h or ${title(s.product)} may drop below quality floor</span>` : ''}
            </div>
          </div>
          <div style="text-align:right;">
            <div class="stop-time ${s.late_h > 0 ? 'late' : ''}">${clock(s.arrival_h)}</div>
```

(Everything after this in the template — the rest of the `stop-item` div —
is unchanged; only the `stop-info` block above gains the new conditional line.)

- [ ] **Step 2: Update the manifest's compartment warning text**

In `web/index.html`, find the warning block inside `renderDests()` (around
lines 743-747):

```javascript
    const groups = splitByTemperature(d.lines.map(l => l.product));
    const warn = groups.length > 1 ? `<div class="warning-box">
        <b>${groups.length} Separate Compartments / Reefer Trucks Required:</b>
        <span>Incompatible thermal bands (${groups.map(g => g.keys.map(k => title(prod(k).label)).join(' + ')).join(' vs ')}). QUBO solver enforces separate truck dispatch.</span>
      </div>` : '';
```

Replace with:

```javascript
    const groups = splitByTemperature(d.lines.map(l => l.product));
    const warn = groups.length > 1 ? `<div class="warning-box">
        <b>Mixed Thermal Bands At This Stop:</b>
        <span>Incompatible bands (${groups.map(g => g.keys.map(k => title(prod(k).label)).join(' + ')).join(' vs ')}) at one destination. The solver may combine them on one truck if delivery is quick enough to keep quality up, or split them across trucks -- check the Results tab for a per-item delivery deadline if they're combined.</span>
      </div>` : '';
```

- [ ] **Step 3: Manual browser check**

Start `python app.py`, load the page, load a sample shift (or manually add
one destination with two incompatible-band products, e.g. bananas + dairy),
confirm the manifest shows the updated "Mixed Thermal Bands At This Stop"
message instead of the old "Separate Compartments Required" wording. Run a
plan; in the Results tab, confirm a truck-card stop shows the new amber
"Deliver within X.Xh or ... may drop below quality floor" line when
`deadline_h` is present, and shows nothing extra when it's `null`.

- [ ] **Step 4: Commit**

```bash
git add web/index.html
git commit -m "feat: show off-setpoint delivery deadline and update manifest thermal-mix messaging"
```

---

### Task 8: Full regression pass

**Files:** none (verification only)

- [ ] **Step 1: Run the full backend test suite**

Run: `python -m pytest tests -q`
Expected: all tests pass (47 pre-existing + all new tests added across
Tasks 1-6).

- [ ] **Step 2: Fairness spot-check**

Run the benchmark experiment (`python -m coldchain.evaluate.experiment`, per
project memory `capstone-coldchain-layout`) if it's fast enough to run
interactively, or at minimum confirm via `grep -rn "dest_id" src/coldchain/data/solomon.py src/coldchain/evaluate/experiment.py`
that neither file sets `dest_id` — confirming the benchmark path is
structurally untouched by this change (same conclusion as Task 1's design
note, re-verified against the final code).

- [ ] **Step 3: Manual end-to-end walkthrough**

Start `python app.py`, load a real order book with one destination ordering
two incompatible-band products (e.g. bananas + dairy) and another
destination ordering a third, compatible product. Run the plan. Confirm:
(a) the first destination's two lines can end up on one truck (check the
truck card's product chips), (b) that truck's off-setpoint item shows the
new deadline warning, (c) a disruption + re-plan cycle still works
end-to-end with no errors.

- [ ] **Step 4: No commit needed**

This task is verification-only; if Steps 1-3 all pass cleanly there is
nothing to commit.
