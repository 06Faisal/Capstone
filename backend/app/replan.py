"""Recovery options after a problem on the road (paper, Section III-D and Section V-D).

Each option is a changed set of routes worked out with the same `schedule` as the morning plan, so its cost
(₹40/km, ₹20 per late minute, value of freshness lost) and arrival times can be compared fairly.
"""
from dataclasses import dataclass
from typing import Optional, Sequence

from . import config, quality
from .live import nearest_area
from .models import Effect, Model, ProblemOption, ProblemKind, Truck
from .planner import PlanRoute, PlanStop, StoredPlan, expected_cost, hhmm, is_late, resequence, schedule, travel
from .store import Store


class OptionRoutes(Model):
    """The routes an option would put in place; applied when the dispatcher chooses it."""
    replace: str
    routes: list[PlanRoute]


@dataclass
class Situation:
    route: PlanRoute
    done: list[PlanStop]
    left: list[PlanStop]
    position: tuple[float, float]
    minute: float


def duration(minutes: float) -> str:
    m = int(round(minutes))
    if m <= 0:
        return "none"
    if m >= 300:
        return f"about {round(m / 60)} hours"
    h, r = divmod(m, 60)
    parts = ([f"{h} hour{'s' if h > 1 else ''}"] if h else []) + ([f"{r} minute{'s' if r != 1 else ''}"] if r else [])
    return " ".join(parts)


def _copy(r: PlanRoute, **changes) -> PlanRoute:
    return r.model_copy(deep=True, update=changes)


def _spare_route(sit: Situation, spare: Truck, depot, color: str, store: Store, best_order: bool, cooling: bool) -> PlanRoute:
    to_truck, _ = travel(depot, sit.position, sit.minute, store)
    takeover_done = sit.minute + to_truck + config.TRANSFER_MINUTES
    stops = [s.model_copy(deep=True) for s in sit.left]
    if best_order:
        stops = resequence(stops, takeover_done, sit.position, store, config.SET_TEMP[sit.route.truck_type])
    return PlanRoute(truck_id=spare.id, truck_type=spare.type, driver=spare.driver, color=color, capacity=spare.capacity, loaded_minute=sit.route.loaded_minute,
                     start_minute=sit.minute, start_position=depot, via=sit.position, stops=stops, end_position=depot,
                     cooling_failed_minute=sit.minute if cooling else None, cooling_restored_minute=takeover_done if cooling else None)


def _left_behind(sit: Situation, cooling: bool) -> PlanRoute:
    """The broken truck keeps only what it already delivered and waits where it stopped."""
    return _copy(sit.route, stops=sit.done, hold_position=sit.position, hold_from=sit.minute, hold_until=None, hold_after=len(sit.done), end_position=None,
                 cooling_failed_minute=sit.minute if cooling else sit.route.cooling_failed_minute)


def candidates(kind: ProblemKind, sit: Situation, spares: Sequence[Truck], depot, color: str, store: Store, ambient) -> list[tuple[str, str, str, list[PlanRoute]]]:
    """(id, name, description, routes) for each option that makes sense for this problem."""
    r, out = sit.route, []
    order = sit.done + sit.left
    warm = quality.rate_per_hour(1.0, ambient[int(sit.minute // 60) % 24], config.SET_TEMP[r.truck_type]) / quality.rate_per_hour(1.0, config.SET_TEMP[r.truck_type], config.SET_TEMP[r.truck_type])
    spare = spares[0] if spares else None
    if kind == "breakdown":
        out.append(("wait", "Wait for the repair", f"{r.truck_id} stays where it is until the mechanic finishes (about {config.EXPECTED_REPAIR_HOURS:g} hours), then carries on with its route.",
                    [_copy(r, stops=order, hold_position=sit.position, hold_from=sit.minute, hold_until=sit.minute + config.EXPECTED_REPAIR_HOURS * 60, hold_after=len(sit.done))]))
    if kind == "cooling":
        out.append(("keep", "Carry on as planned", f"{r.truck_id} keeps driving its route while the cargo slowly warms.",
                    [_copy(r, stops=order, cooling_failed_minute=sit.minute)]))
        reordered = resequence(sit.left, sit.minute, sit.position, store, config.SET_TEMP[r.truck_type], warm_factor=warm)
        out.append(("reorder", "Carry on, fastest-spoiling first", f"{r.truck_id} keeps driving but changes the stop order so the goods that spoil fastest arrive first.",
                    [_copy(r, stops=sit.done + reordered, cooling_failed_minute=sit.minute)]))
    if kind == "traffic":
        out.append(("keep", "Keep the planned order", f"{r.truck_id} sits through the traffic and visits the shops as planned.",
                    [_copy(r, stops=order, slowdown_from=sit.minute, slowdown=config.TRAFFIC_SLOWDOWN)]))
        reordered = resequence(sit.left, sit.minute, sit.position, store, config.SET_TEMP[r.truck_type], slowdown=config.TRAFFIC_SLOWDOWN)
        out.append(("reorder", "Change the stop order", f"{r.truck_id} visits the shops in a new order chosen for the traffic right now.",
                    [_copy(r, stops=sit.done + reordered, slowdown_from=sit.minute, slowdown=config.TRAFFIC_SLOWDOWN)]))
    if kind in ("breakdown", "cooling") and spare:
        out.append(("spare", "Send the spare truck", f"Spare truck {spare.id} leaves the depot now, takes over the cargo (about {config.TRANSFER_MINUTES:g} minutes) and visits the shops in the planned order.",
                    [_left_behind(sit, kind == "cooling"), _spare_route(sit, spare, depot, color, store, False, kind == "cooling")]))
        out.append(("spare-best", "Spare truck, best new order", f"Spare truck {spare.id} takes over the cargo and visits the shops in a new order chosen for the traffic right now.",
                    [_left_behind(sit, kind == "cooling"), _spare_route(sit, spare, depot, color, store, True, kind == "cooling")]))
    return out


def from_here(r: PlanRoute, sit: Situation) -> PlanRoute:
    """The part of a route still to come: only the stops not delivered yet, starting where the truck is now.
    Delivered stops are history, so they are never simulated again when the options are compared."""
    left_ids = {s.order_id for s in sit.left}
    if r.via is not None:  # a spare truck: starts at the depot and carries only what is left already
        return r
    stops = [s for s in r.stops if s.order_id in left_ids]
    gone = len(r.stops) - len(stops)
    return r.model_copy(update={"stops": stops, "start_position": sit.position, "start_minute": sit.minute,
                                "hold_after": max(0, r.hold_after - gone), "hold_from": sit.minute if r.hold_position is not None else r.hold_from})


def evaluate(plan: StoredPlan, sit: Situation, options, store: Store, ambient) -> tuple[list[ProblemOption], list[OptionRoutes]]:
    """Cost of each option for the rest of the day. The other trucks are worked out once; for the truck with the problem only
    its remaining stops are simulated, from where it is now."""
    others = sum(expected_cost(r, store, ambient) for r in plan.routes if r.truck_id != sit.route.truck_id)
    base_km = schedule(from_here(sit.route, sit), store, ambient).km
    left_ids = {s.order_id for s in sit.left}
    results = []
    for oid, name, desc, routes in options:
        scheds = [schedule(from_here(r, sit), store, ambient) for r in routes]
        cost = others + sum(s.cost for s in scheds)
        effects, late_min, on_time = [], 0.0, 0
        for r, sc in zip(routes, scheds):
            for s, eta, qs in zip(from_here(r, sit).stops, sc.etas, sc.qualities):
                if s.order_id not in left_ids or eta is None:
                    continue
                late = is_late(eta, s.window_until)
                late_min += max(0.0, round(eta) - s.window_until)
                on_time += not late
                effects.append(Effect(place=f"{s.shop}, {s.area}", product=", ".join(it.product for it in s.items), closes=hhmm(s.window_until), eta=hhmm(eta),
                                      late=late, freshness=quality.label(min(qs))))
        results.append((oid, name, desc, routes, cost, effects, late_min, on_time, sum(s.km for s in scheds) - base_km))
    results.sort(key=lambda x: x[4])
    best = results[0][4] if results else 0
    second = results[1][4] if len(results) > 1 else None
    out, stored = [], []
    for i, (oid, name, desc, routes, cost, effects, late_min, on_time, extra) in enumerate(results):
        if i == 0:
            note = "Lowest estimated cost."
            if second is not None and second - best < 0.02 * best:
                note += " Only slightly better than the next choice, so either is fine."
        else:
            note = f"About ₹{round(cost - best):,} more than the best choice."
        if late_min > 0:
            note += f" {len(effects) - on_time} of {len(effects)} deliveries arrive after the shop's delivery time."
        out.append(ProblemOption(id=oid, name=name, description=desc, estimated_cost=round(cost), on_time=f"{on_time} of {len(effects)}", total_delay=duration(late_min),
                                 extra_km=round(max(0.0, extra), 1), recommended=i == 0, note=note, effects=effects))
        stored.append(OptionRoutes(replace=sit.route.truck_id, routes=routes))
    return out, stored


TITLES = {
    "breakdown": ("Truck {t} broke down near {a}", "{n} deliveries are waiting. Repair will take about {h:g} hours."),
    "cooling": ("Cooling stopped on truck {t} near {a}", "The cargo is warming. {n} deliveries are still on board."),
    "traffic": ("Heavy traffic for truck {t} near {a}", "{n} deliveries left. Traffic is about {s:g} times slower than usual."),
    "cannot-deliver": ("Truck {t} could not deliver near {a}", "The driver could not hand over the goods at the next stop."),
    "other": ("Driver of {t} reported a problem near {a}", "Call the driver for details."),
}


def title(kind: ProblemKind, truck_id: str, position, n_left: int) -> tuple[str, str]:
    t, s = TITLES[kind]
    fill = dict(t=truck_id, a=nearest_area(position), n=n_left, h=config.EXPECTED_REPAIR_HOURS, s=config.TRAFFIC_SLOWDOWN)
    return t.format(**fill), s.format(**fill)


def free_spares(plan: StoredPlan, trucks: Sequence[Truck], truck_type: str) -> list[Truck]:
    in_use = {r.truck_id for r in plan.routes}
    return [t for t in trucks if t.spare and t.available_today and t.type == truck_type and t.id not in in_use]


def worst_cost(options: Sequence[ProblemOption]) -> Optional[float]:
    return max((o.estimated_cost for o in options), default=None)
