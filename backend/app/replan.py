"""Recovery options after a problem on the road (paper, Section III-D and Section V-D).

Each option is a changed set of routes worked out with the same `schedule` as the morning plan, so its cost
(₹40/km, ₹20 per late minute, value of freshness lost) and arrival times can be compared fairly.
"""
import hashlib
import json
from dataclasses import dataclass
from typing import Optional, Sequence

from . import config, quality
from .live import nearest_area
from .models import Effect, Model, ProblemOption, ProblemKind, Truck
from .planner import PlanRoute, PlanStop, StoredPlan, expected_cost, hhmm, is_late, item_value, resequence, route_set_point, schedule, travel
from .store import Store


class OptionRoutes(Model):
    """The routes an option would put in place; applied when the dispatcher chooses it."""
    replace: str
    routes: list[PlanRoute]
    based_on: str = ""  # shape() of the truck's route the option was worked out for; it no longer applies once that changes


def shape(r: PlanRoute) -> str:
    """What a route is, leaving out what only adds to it as the day goes (temperature readings, cooling coming back).
    Two equal shapes mean nothing was moved or reported on this truck in between."""
    r = PlanRoute.model_validate(r.model_dump())  # the same types as when read back from the database (511 and 511.0 are one time)
    keys = ("truck_id", "start_minute", "start_position", "via", "hold_position", "hold_from", "hold_until", "hold_after", "slowdown_from", "slowdown", "cooling_failed_minute")
    body = json.dumps([[s.key for s in r.stops], *[getattr(r, k) for k in keys]])
    return hashlib.sha1(body.encode()).hexdigest()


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
    depot = spare.base_position or depot  # it leaves from, and returns to, its own depot
    to_truck, _ = travel(depot, sit.position, sit.minute, store)
    takeover_done = sit.minute + to_truck + config.TRANSFER_MINUTES
    stops = [s.model_copy(deep=True) for s in sit.left]
    if best_order:
        stops = resequence(stops, takeover_done, sit.position, store, route_set_point(sit.route))
    return PlanRoute(truck_id=spare.id, truck_type=spare.type, driver=spare.driver, color=color, capacity=spare.capacity, loaded_minute=sit.route.loaded_minute,
                     start_minute=sit.minute, start_position=depot, via=sit.position, stops=stops, end_position=depot, base=spare.base if spare.base_position else "",
                     cooling_failed_minute=sit.minute if cooling else None, cooling_restored_minute=takeover_done if cooling else None)


def _left_behind(sit: Situation, cooling: bool) -> PlanRoute:
    """The broken truck keeps only what it already delivered and waits where it stopped."""
    return _copy(sit.route, stops=sit.done, hold_position=sit.position, hold_from=sit.minute, hold_until=None, hold_after=len(sit.done), end_position=None,
                 cooling_failed_minute=sit.minute if cooling else sit.route.cooling_failed_minute,
                 cooling_restored_minute=None if cooling else sit.route.cooling_restored_minute)


def candidates(kind: ProblemKind, sit: Situation, spares: Sequence[Truck], depot, color: str, store: Store, ambient) -> list[tuple[str, str, str, list[PlanRoute]]]:
    """(id, name, description, routes) for each option that makes sense for this problem."""
    r, out = sit.route, []
    order = sit.done + sit.left
    set_c = route_set_point(r)
    warm = quality.rate_per_hour(1.0, ambient[int(sit.minute // 60) % 24], set_c) / quality.rate_per_hour(1.0, set_c, set_c)
    spare = spares[0] if spares else None
    if kind == "breakdown":
        out.append(("wait", "Wait for the repair", f"{r.truck_id} stays where it is until the mechanic finishes (about {config.EXPECTED_REPAIR_HOURS:g} hours), then carries on with its route.",
                    [_copy(r, stops=order, hold_position=sit.position, hold_from=sit.minute, hold_until=sit.minute + config.EXPECTED_REPAIR_HOURS * 60, hold_after=len(sit.done))]))
    if kind == "cooling":
        out.append(("keep", "Carry on as planned", f"{r.truck_id} keeps driving its route while the cargo slowly warms.",
                    [_copy(r, stops=order, cooling_failed_minute=sit.minute, cooling_restored_minute=None)]))
        reordered = resequence(sit.left, sit.minute, sit.position, store, set_c, warm_factor=warm)
        out.append(("reorder", "Carry on, fastest-spoiling first", f"{r.truck_id} keeps driving but changes the stop order so the goods that spoil fastest arrive first.",
                    [_copy(r, stops=sit.done + reordered, cooling_failed_minute=sit.minute, cooling_restored_minute=None)]))
    if kind == "traffic":
        out.append(("keep", "Keep the planned order", f"{r.truck_id} sits through the traffic and visits the shops as planned.",
                    [_copy(r, stops=order, slowdown_from=sit.minute, slowdown=config.TRAFFIC_SLOWDOWN)]))
        reordered = resequence(sit.left, sit.minute, sit.position, store, set_c, slowdown=config.TRAFFIC_SLOWDOWN)
        out.append(("reorder", "Change the stop order", f"{r.truck_id} visits the shops in a new order chosen for the traffic right now.",
                    [_copy(r, stops=sit.done + reordered, slowdown_from=sit.minute, slowdown=config.TRAFFIC_SLOWDOWN)]))
    if kind == "cannot-deliver" and sit.left:
        stuck, rest = stuck_and_rest(sit)
        where = f"the collection for {stuck[0].shop}" if stuck[0].kind == "collect" else stuck[0].shop
        out.append(("later", "Try again at the end", f"{r.truck_id} goes to the other stops first and comes back to {where} last.",
                    [_copy(r, stops=sit.done + rest + stuck)]))
        back = ("Nothing is collected for it today; the order stays on the list, to be planned again." if stuck[0].kind == "collect" else
                f"{stuck[0].shop}'s goods ride back to the depot and stay on the order list, to be planned again once the truck is back.")
        out.append(("return", "Leave it for today" if stuck[0].kind == "collect" else "Bring the goods back", f"{back} Their value counts as not delivered today.",
                    [_copy(r, stops=sit.done + rest)]))
    if kind in ("breakdown", "cooling") and spare:
        out.append(("spare", "Send the spare truck", f"Spare truck {spare.id} leaves the depot now, takes over the cargo (about {config.TRANSFER_MINUTES:g} minutes) and visits the shops in the planned order.",
                    [_left_behind(sit, kind == "cooling"), _spare_route(sit, spare, depot, color, store, False, kind == "cooling")]))
        out.append(("spare-best", "Spare truck, best new order", f"Spare truck {spare.id} takes over the cargo and visits the shops in a new order chosen for the traffic right now.",
                    [_left_behind(sit, kind == "cooling"), _spare_route(sit, spare, depot, color, store, True, kind == "cooling")]))
    return out


def stuck_and_rest(sit: Situation) -> tuple[list[PlanStop], list[PlanStop]]:
    """The next stop, which could not be done, with its drop if it was a collection (they move together), and the other stops left."""
    first = sit.left[0]
    stuck = [s for s in sit.left if s is first or (first.kind == "collect" and s.kind == "drop" and s.order_id == first.order_id)]
    return stuck, [s for s in sit.left if all(s is not x for x in stuck)]


def from_here(r: PlanRoute, sit: Situation) -> PlanRoute:
    """The part of a route still to come: only the stops not delivered yet, starting where the truck is now.
    Delivered stops are history, so they are never simulated again when the options are compared."""
    left_ids = {s.key for s in sit.left}
    if r.via is not None:  # a spare truck: starts at the depot and carries only what is left already
        return r
    stops = [s for s in r.stops if s.key in left_ids]
    gone = len(r.stops) - len(stops)
    return r.model_copy(update={"stops": stops, "start_position": sit.position, "start_minute": sit.minute,
                                "hold_after": max(0, r.hold_after - gone), "hold_from": sit.minute if r.hold_position is not None else r.hold_from})


def evaluate(plan: StoredPlan, sit: Situation, options, store: Store, ambient) -> tuple[list[ProblemOption], list[OptionRoutes]]:
    """Cost of each option for the rest of the day. The other trucks are worked out once; for the truck with the problem only
    its remaining stops are simulated, from where it is now."""
    others = sum(expected_cost(r, store, ambient) for r in plan.routes if r.truck_id != sit.route.truck_id)
    base_km = schedule(from_here(sit.route, sit), store, ambient).km
    left_ids = {s.key for s in sit.left}
    results = []
    for oid, name, desc, routes in options:
        scheds = [schedule(from_here(r, sit), store, ambient) for r in routes]
        cost = others + sum(s.cost for s in scheds)
        effects, late_min, on_time = [], 0.0, 0
        planned = {s.key for r in routes for s in r.stops}
        for s in sit.left:  # goods an option does not deliver today (brought back): their value is lost for today
            if s.kind == "drop" and s.key not in planned:
                cost += sum(item_value(it) for it in s.items)
                effects.append(Effect(place=f"{s.shop}, {s.area}", product=", ".join(it.product for it in s.items), closes=hhmm(s.window_until), eta="Not today",
                                      late=True, freshness="Watch"))
        for r, sc in zip(routes, scheds):
            for s, eta, qs in zip(from_here(r, sit).stops, sc.etas, sc.qualities):
                if s.key not in left_ids or eta is None or s.kind == "collect":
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
        if late_min > 0 or on_time < len(effects):
            note += f" {len(effects) - on_time} of {len(effects)} deliveries are not on time today."
        out.append(ProblemOption(id=oid, name=name, description=desc, estimated_cost=round(cost), on_time=f"{on_time} of {len(effects)}", total_delay=duration(late_min),
                                 extra_km=round(max(0.0, extra), 1), recommended=i == 0, note=note, effects=effects))
        stored.append(OptionRoutes(replace=sit.route.truck_id, routes=routes))
    return out, stored


TITLES = {
    "breakdown": ("Truck {t} broke down near {a}", "{n} deliveries are waiting. Repair will take about {h:g} hours."),
    "cooling": ("Cooling stopped on truck {t} near {a}", "The cargo is warming. {n} deliveries are still on board."),
    "traffic": ("Heavy traffic for truck {t} near {a}", "{n} deliveries left. Traffic is about {s:g} times slower than usual."),
    "cannot-deliver": ("Truck {t} could not deliver near {a}", "The driver could not hand over the goods at the next stop. Until you decide, that stop moves to the end of the truck's list."),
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
