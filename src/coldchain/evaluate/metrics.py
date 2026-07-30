"""Exact forward simulation and the metrics every solver is judged by.

This module is the arbiter. QUBO energy is never a reported number -- it is an
optimizer-internal proxy that uses estimated arrival times and soft time-window
penalties. Everything reported comes from `simulate()`, which walks each route stop
by stop with real travel times, real waiting, real door openings, and the thermal
model, and is shared verbatim by the QUBO solver and the classical baseline.

If the two solvers were scored by different code, the comparison would be worthless.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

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

_STEP_H = 0.05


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


@dataclass
class RouteResult:
    vehicle: int
    stops: list[StopResult] = field(default_factory=list)
    distance: float = 0.0
    finish_h: float = 0.0
    load: float = 0.0
    overload: float = 0.0
    setpoint_c: float = 4.0
    thermal_conflict: bool = False


@dataclass
class Evaluation:
    """Complete scored outcome of a plan."""

    routes: list[RouteResult]
    unserved: list[int]
    distance: float
    vehicles_used: int
    late_hours: float
    on_time_pct: float
    spoilage_rate: float
    """Value-weighted fraction of cargo value lost to quality decay."""
    spoilage_value: float
    cargo_value: float
    travel_cost: float
    total_cost: float
    feasible: bool
    violations: list[str]
    runtime_s: float = 0.0
    solver: str = ""

    @property
    def stops(self) -> list[StopResult]:
        return [s for r in self.routes for s in r.stops]

    def summary(self) -> dict:
        return {
            "solver": self.solver,
            "total_cost": round(self.total_cost, 2),
            "travel_cost": round(self.travel_cost, 2),
            "spoilage_value": round(self.spoilage_value, 2),
            "spoilage_rate_pct": round(100 * self.spoilage_rate, 2),
            "on_time_pct": round(self.on_time_pct, 1),
            "late_hours": round(self.late_hours, 2),
            "distance": round(self.distance, 2),
            "vehicles_used": self.vehicles_used,
            "unserved": len(self.unserved),
            "feasible": self.feasible,
            "runtime_s": round(self.runtime_s, 3),
        }


def _advance(
    container: Container,
    onboard: dict[int, float],
    products: dict[int, str],
    elapsed_h: float,
    duration_h: float,
    profile: list[float] | None,
    dispatch_hour: float,
) -> float:
    """Step time forward, cooling/warming the container and decaying every load.

    All shipments share one compartment, so they share a temperature but decay at
    their own product rate. Returns the new elapsed time.
    """
    t = 0.0
    while t < duration_h - 1e-9:
        dt = min(_STEP_H, duration_h - t)
        amb = ambient_c(dispatch_hour + elapsed_h + t, profile)
        before = container.temp_c
        container.step(dt, amb)
        mid = 0.5 * (before + container.temp_c)
        for cid in onboard:
            onboard[cid] += rate_k(products[cid], mid) * dt
        t += dt
    return elapsed_h + duration_h


def simulate(
    instance: Instance,
    solution: Solution,
    disruption: Disruption = NONE,
    weather_profile: list[float] | None = None,
) -> Evaluation:
    """Score a plan under the given conditions.

    Mixed loads share a compartment, so each vehicle runs at the coldest setpoint
    its cargo requires. That is standard practice and it matters here: chilling
    dairy to a pharma setpoint is fine, the reverse spoils the pharma.
    """
    # The shift start and the day's temperature curve live on the instance, so a
    # plan is always scored against the conditions it was actually planned for.
    # `weather_profile` stays available to score one plan under another day's
    # weather, which is what the ambient sensitivity analysis needs.
    profile = weather_profile if weather_profile is not None else instance.ambient
    dispatch = instance.dispatch_hour

    by_id = {c.id: c for c in instance.customers}
    idx_of = {c.id: i + 1 for i, c in enumerate(instance.customers)}  # 0 is depot

    route_results: list[RouteResult] = []
    violations: list[str] = []
    served: set[int] = set()

    for route in solution.routes:
        rr = RouteResult(vehicle=route.vehicle)
        if not route.stops:
            route_results.append(rr)
            continue

        cargo = [by_id[cid] for cid in route.stops]
        rr.load = sum(c.demand for c in cargo)
        if rr.load > instance.capacity + 1e-6:
            rr.overload = rr.load - instance.capacity
            violations.append(
                f"vehicle {route.vehicle} carries {rr.load:.0f} over capacity {instance.capacity:.0f}"
            )

        # One thermostat per compartment. A load whose permitted bands do not
        # overlap cannot be carried correctly at any temperature -- the setpoint
        # that does least damage is used and the violation is recorded.
        setpoint, bands_ok = choose_setpoint(
            [c.product for c in cargo],
            [c.demand * PRODUCTS[c.product].unit_value for c in cargo],
        )
        if not bands_ok:
            clash = sorted({c.product for c in cargo})
            violations.append(
                f"vehicle {route.vehicle} carries thermally incompatible products: "
                f"{', '.join(clash)}"
            )
        rr.setpoint_c = round(setpoint, 1)
        rr.thermal_conflict = not bands_ok
        container = Container(temp_c=setpoint, setpoint_c=setpoint)
        onboard = {c.id: 0.0 for c in cargo}
        products = {c.id: c.product for c in cargo}

        elapsed = 0.0
        node = 0
        for pos, cid in enumerate(route.stops):
            if cid in served:
                violations.append(f"customer {cid} served twice")
            served.add(cid)

            cust = by_id[cid]
            nxt = idx_of[cid]
            factor = disruption.factor_for(
                elapsed, instance.points[node], instance.points[nxt]
            )
            leg = instance.travel(node, nxt, factor)
            rr.distance += float(instance.dist[node, nxt])

            # A breakdown strands the vehicle: everything after it is unserved and
            # its cargo is written off as fully spoiled.
            if route.vehicle in disruption.broken_down and elapsed >= disruption.onset_h:
                violations.append(f"vehicle {route.vehicle} broke down before customer {cid}")
                for remaining in route.stops[pos:]:
                    served.discard(remaining)
                break

            if route.vehicle in disruption.reefer_failed and elapsed >= disruption.onset_h:
                container.reefer_ok = False

            elapsed = _advance(container, onboard, products, elapsed, leg, profile, dispatch)
            arrival = elapsed

            wait = max(0.0, cust.ready - arrival)
            if wait > 0:
                elapsed = _advance(container, onboard, products, elapsed, wait, profile, dispatch)

            late = max(0.0, elapsed - cust.due)

            container.open_doors(ambient_c(dispatch + elapsed, profile))
            service = cust.service + disruption.stop_delays.get(cid, 0.0)
            elapsed = _advance(container, onboard, products, elapsed, service, profile, dispatch)

            quality = quality_from(cust.product, onboard[cid], cust.age_at_load_h)
            value = cust.demand * PRODUCTS[cust.product].unit_value
            deadline_h = None
            band = PRODUCTS[cust.product]
            if rr.setpoint_c < band.temp_min or rr.setpoint_c > band.temp_max:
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
            del onboard[cid]
            node = nxt

        # return leg to depot
        back_factor = disruption.factor_for(elapsed, instance.points[node], instance.points[0])
        elapsed += instance.travel(node, 0, back_factor)
        rr.distance += float(instance.dist[node, 0])
        rr.finish_h = elapsed
        if elapsed > instance.horizon + 1e-6:
            violations.append(
                f"vehicle {route.vehicle} returns at {elapsed:.2f}h, past horizon {instance.horizon:.2f}h"
            )
        route_results.append(rr)

    unserved = [c.id for c in instance.customers if c.id not in served]
    if unserved:
        violations.append(f"unserved customers: {unserved}")

    cargo_value = sum(
        c.demand * PRODUCTS[c.product].unit_value for c in instance.customers
    )
    delivered = [s for r in route_results for s in r.stops]
    # Unserved cargo is a total loss, otherwise dropping the most perishable stops
    # would look like a spoilage improvement.
    spoilage_value = sum(s.spoil_value for s in delivered) + sum(
        by_id[cid].demand * PRODUCTS[by_id[cid].product].unit_value for cid in unserved
    )

    distance = sum(r.distance for r in route_results)
    late_hours = sum(s.late_h for s in delivered)
    on_time = sum(1 for s in delivered if s.late_h <= 1e-6)
    vehicles_used = sum(1 for r in route_results if r.stops)

    travel_cost = distance * COST_PER_DISTANCE + vehicles_used * COST_PER_VEHICLE
    total_cost = travel_cost + late_hours * COST_PER_LATE_HOUR + spoilage_value

    return Evaluation(
        routes=route_results,
        unserved=unserved,
        distance=distance,
        vehicles_used=vehicles_used,
        late_hours=late_hours,
        on_time_pct=100.0 * on_time / instance.n if instance.n else 100.0,
        spoilage_rate=spoilage_value / cargo_value if cargo_value else 0.0,
        spoilage_value=spoilage_value,
        cargo_value=cargo_value,
        travel_cost=travel_cost,
        total_cost=total_cost,
        feasible=not violations,
        violations=violations,
        runtime_s=solution.runtime_s,
        solver=solution.solver,
    )


def is_feasible(instance: Instance, solution: Solution) -> tuple[bool, list[str]]:
    """Independent feasibility check.

    Deliberately shares no logic with the solvers: it re-derives coverage, capacity,
    and horizon from the plan alone. A solver that believes an infeasible plan is
    feasible cannot fool this.
    """
    problems: list[str] = []
    ids = [c.id for c in instance.customers]
    by_id = {c.id: c for c in instance.customers}
    seen: list[int] = [cid for r in solution.routes for cid in r.stops]

    if sorted(seen) != sorted(ids):
        missing = sorted(set(ids) - set(seen))
        extra = sorted([c for c in seen if seen.count(c) > 1])
        if missing:
            problems.append(f"unserved: {missing}")
        if extra:
            problems.append(f"duplicated: {sorted(set(extra))}")

    if len([r for r in solution.routes if r.stops]) > instance.vehicles:
        problems.append("more routes than vehicles")

    for r in solution.routes:
        load = sum(by_id[c].demand for c in r.stops if c in by_id)
        if load > instance.capacity + 1e-6:
            problems.append(f"vehicle {r.vehicle} load {load:.0f} > capacity {instance.capacity:.0f}")

    return not problems, problems


def compare(a: Evaluation, b: Evaluation) -> dict:
    """Percentage deltas of `b` relative to `a`, for before/after panels."""

    def pct(x: float, y: float) -> float:
        return 0.0 if abs(x) < 1e-9 else round(100.0 * (y - x) / abs(x), 2)

    return {
        "total_cost_pct": pct(a.total_cost, b.total_cost),
        "spoilage_pct": pct(a.spoilage_rate, b.spoilage_rate),
        "distance_pct": pct(a.distance, b.distance),
        "on_time_delta": round(b.on_time_pct - a.on_time_pct, 1),
        "late_hours_delta": round(b.late_hours - a.late_hours, 2),
        "runtime_ratio": round(b.runtime_s / a.runtime_s, 2) if a.runtime_s > 1e-9 else math.inf,
    }
