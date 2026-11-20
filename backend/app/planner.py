"""Builds the day's plan and works out arrival times, freshness and cost for any order of stops.

The same `simulate` is used for the morning plan and for every recovery option, so all figures the
dispatcher compares are worked out the same way (paper, Section III-D).
"""
import datetime as dt
import hashlib
from dataclasses import dataclass, field
from typing import Optional, Sequence

from pydantic import PrivateAttr

from . import catalogue, config, geo, quality, vrp
from .models import LatLng, Model, Order, OrderItem, Product, StaleGoods, Truck, TruckType
from .store import Store


def minute_of(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def hhmm(minute: float) -> str:
    m = int(round(minute)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------- What is stored
class PlanStop(Model):
    order_id: str
    shop: str
    area: str
    address: str
    position: LatLng
    items: list[OrderItem]
    where: list[str]
    window_from: int
    window_until: int
    eta: float  # minutes since midnight; -1 while waiting for a decision
    q0: list[float]


class PlanRoute(Model):
    truck_id: str
    truck_type: TruckType
    driver: str
    color: str
    capacity: float
    loaded_minute: float  # when the cargo was loaded; freshness counts from here
    start_minute: float
    start_position: LatLng
    via: Optional[LatLng] = None  # a spare truck first drives here and takes over the cargo
    stops: list[PlanStop]
    end_position: Optional[LatLng]  # None: the truck does not return (it is waiting for repair)
    hold_position: Optional[LatLng] = None  # where the truck stopped (breakdown, cooling failure)
    hold_from: Optional[float] = None
    hold_until: Optional[float] = None  # None: until someone decides
    hold_after: int = 0  # stops delivered before the hold
    slowdown_from: Optional[float] = None
    slowdown: float = 1.0
    cooling_failed_minute: Optional[float] = None
    cooling_restored_minute: Optional[float] = None
    readings: list[tuple[float, float]] = []  # (minute, °C) entered by the driver, oldest first


class StoredPlan(Model):
    date: str
    key: str
    depot: LatLng
    planned_cost: float = 0.0
    routes: list[PlanRoute]
    unplanned: list[str]
    checks: list[str]
    stale: list[StaleGoods] = []
    _saved: Optional[str] = PrivateAttr(default=None)  # the record as read from the database, so a save can tell if someone else changed it meanwhile


# ---------------- Working out a route
@dataclass
class Cooling:
    failed_minute: float
    restored_minute: Optional[float]
    ambient: list[float]


@dataclass
class StopResult:
    eta: float
    late: float
    qualities: list[float]
    loss_rs: float


@dataclass
class RouteResult:
    stops: list[StopResult]
    km: float
    late_minutes: float
    end_eta: Optional[float] = None

    def cost(self) -> float:
        return self.km * config.COST_PER_KM + self.late_minutes * config.COST_PER_LATE_MINUTE + sum(s.loss_rs for s in self.stops)


def set_point(truck_type: TruckType, items: Sequence[OrderItem]) -> float:
    """What the truck is set to for this load: the middle of the temperatures every product on board accepts, within what
    the truck can do. Goods that share a truck always overlap (catalogue.conflicts), so the range is never empty."""
    lo, hi = config.TRUCK_RANGE[truck_type]
    for it in items:
        lo, hi = max(lo, it.storage_min_c), min(hi, it.storage_max_c)
    return round((lo + hi) / 2, 1) if items and lo <= hi else config.SET_TEMP[truck_type]


def route_set_point(route: "PlanRoute") -> float:
    """The setting for the whole load, as loaded at the depot (or taken over by a spare truck)."""
    return set_point(route.truck_type, [it for s in route.stops for it in s.items])


def alarm_limit(truck_type: TruckType, items: Sequence[OrderItem]) -> float:
    """Above this reading the goods on board are too warm: the warmest temperature they all accept, plus a small margin
    (none for medicines, where any reading above their range is an excursion)."""
    if not items:
        return config.TRUCK_RANGE[truck_type][1] + config.ALARM_MARGIN_C
    margin = 0.0 if any(it.category == "vaccines and medicines" for it in items) else config.ALARM_MARGIN_C
    return min(it.storage_max_c for it in items) + margin


def item_load(it: OrderItem) -> float:
    return it.quantity * config.LOAD_PER_UNIT[it.unit]


def item_value(it: OrderItem) -> float:
    return item_load(it) * config.VALUE_PER_LOAD_UNIT


def starting_quality(it: OrderItem, packed_on: dt.date, dispatch: dt.datetime) -> float:
    """Freshness at dispatch, from how long ago it was packed (kept at its storage temperature since)."""
    packed = dt.datetime.combine(packed_on, dt.time())
    age_h = max(0.0, (dispatch - packed).total_seconds() / 3600.0)
    return quality.quality_after(1.0, it.half_life_hours, age_h)


def _item_quality(it: OrderItem, q0: float, depart: float, arrive: float, cooling: Optional[Cooling], set_c: float,
                  readings: Sequence[tuple[float, float]] = ()) -> float:
    """Quality on arrival. Cargo sits at its storage temperature, plus however much warmer than the truck's set temperature
    the driver's latest reading was; after a cooling failure it warms towards the outside temperature."""
    store_c = quality.storage_temp(it.storage_min_c, it.storage_max_c)
    warm_readings = [(m, c) for m, c in readings if c > set_c]
    if (cooling is None or arrive <= cooling.failed_minute) and not any(m < arrive for m, _ in warm_readings):
        return quality.quality_after(q0, it.half_life_hours, (arrive - depart) / 60.0)
    exponent, t, step = 0.0, depart, 10.0
    while t < arrive:
        dt_min = min(step, arrive - t)
        mid = t + dt_min / 2
        latest = next((c for m, c in reversed(readings) if m <= mid), None)
        temp = store_c + max(0.0, latest - set_c) if latest is not None else store_c
        if cooling is not None and mid >= cooling.failed_minute and (cooling.restored_minute is None or mid < cooling.restored_minute):
            amb = cooling.ambient[int(mid // 60) % 24]
            temp = max(temp, quality.cargo_temp_after_failure(set_c, amb, (mid - cooling.failed_minute) / 60.0))
        exponent += quality.rate_per_hour(it.half_life_hours, temp, store_c) * dt_min / 60.0
        t += dt_min
    return q0 * pow(2.718281828459045, -exponent)


def simulate(stops: Sequence[PlanStop], start_minute: float, start_position: LatLng, end_position: Optional[LatLng], store: Store,
             set_c: float, cooling: Optional[Cooling] = None, slowdown_from: Optional[float] = None, slowdown: float = 1.0,
             depart_minute: Optional[float] = None, readings: Sequence[tuple[float, float]] = ()) -> RouteResult:
    """Drive the stops in this order from `start_position` at `start_minute` with time-of-day traffic, and report what happens."""
    points = [start_position, *[s.position for s in stops]] + ([end_position] if end_position else [])
    minutes, km = geo.free_flow(points, store)
    t, prev, results, late_total, dist = start_minute, 0, [], 0.0, 0.0
    depart = depart_minute if depart_minute is not None else start_minute
    for i, s in enumerate(stops, start=1):
        factor = geo.traffic_factor(t) * (slowdown if slowdown_from is not None and t >= slowdown_from else 1.0)
        arrive = max(t + minutes[prev][i] * factor, s.window_from)
        dist += km[prev][i]
        late = max(0.0, round(arrive) - s.window_until)
        qs = [_item_quality(it, q0, depart, arrive, cooling, set_c, readings) for it, q0 in zip(s.items, s.q0)]
        loss = sum(item_value(it) if q < config.ACCEPT_QUALITY else item_value(it) * (q0 - q) / q0 for it, q, q0 in zip(s.items, qs, s.q0))
        results.append(StopResult(arrive, late, qs, loss))
        late_total += late
        t, prev = arrive + config.SERVICE_MINUTES, i
    end_eta = None
    if end_position:
        dist += km[prev][len(points) - 1]
        end_eta = t + minutes[prev][len(points) - 1] * geo.traffic_factor(t)
    return RouteResult(results, dist, late_total, end_eta)


def travel(a: LatLng, b: LatLng, minute: float, store: Store) -> tuple[float, float]:
    """Minutes (with traffic at that time) and km from a to b."""
    minutes, km = geo.free_flow([a, b], store)
    return minutes[0][1] * geo.traffic_factor(minute), km[0][1]


@dataclass
class Waypoint:
    position: LatLng
    arrive: Optional[float]
    leave: Optional[float]


@dataclass
class Schedule:
    """Everything that follows from a route: arrival time and freshness at each stop, km, cost and where the truck is when."""
    etas: list[Optional[float]]  # None: waiting for a decision
    qualities: list[list[float]]
    km: float
    late_minutes: float
    loss_rs: float
    waypoints: list[Waypoint]

    @property
    def cost(self) -> float:
        return self.km * config.COST_PER_KM + self.late_minutes * config.COST_PER_LATE_MINUTE + self.loss_rs


@dataclass
class Progress:
    """What has really happened on a route so far, so times shown follow the truck and not only the plan."""
    loaded_at: Optional[float] = None  # when loading at the depot finished; None: not loaded yet
    delivered: dict[str, float] = field(default_factory=dict)  # order id -> minute the delivery was confirmed


def schedule(route: PlanRoute, store: Store, ambient: Sequence[float], now: Optional[float] = None, progress: Optional[Progress] = None) -> Schedule:
    """Work out a route. Used for the morning plan, the live view and every recovery option, so all figures match.
    With `progress`, delivered stops keep their real times and the rest is worked out from the last delivery
    (or from the real loading time, or from now if the truck has not left yet)."""
    if progress is not None and (progress.delivered or route.via is None):
        return _schedule_from(route, store, ambient, now, progress)
    set_c = route_set_point(route)
    cooling = Cooling(route.cooling_failed_minute, route.cooling_restored_minute, list(ambient)) if route.cooling_failed_minute is not None else None
    sim = dict(store=store, set_c=set_c, cooling=cooling, slowdown_from=route.slowdown_from, slowdown=route.slowdown, depart_minute=route.loaded_minute,
               readings=route.readings)
    t, pos, km = route.start_minute, route.start_position, 0.0
    points = [Waypoint(pos, None, t)]
    if route.via:
        mins, d = travel(pos, route.via, t, store)
        km += d
        points.append(Waypoint(route.via, t + mins, t + mins + config.TRANSFER_MINUTES))
        t, pos = t + mins + config.TRANSFER_MINUTES, route.via

    held = route.hold_position is not None
    first = route.stops[: route.hold_after] if held else route.stops
    r1 = simulate(first, t, pos, None if held else route.end_position, **sim)
    etas: list[Optional[float]] = [r.eta for r in r1.stops]
    quals = [r.qualities for r in r1.stops]
    km += r1.km
    late, loss = r1.late_minutes, sum(r.loss_rs for r in r1.stops)
    points += [Waypoint(s.position, r.eta, r.eta + config.SERVICE_MINUTES) for s, r in zip(first, r1.stops)]

    if held:
        last = first[-1].position if first else pos
        km += travel(last, route.hold_position, route.hold_from or t, store)[1]
        points.append(Waypoint(route.hold_position, route.hold_from, route.hold_until))
        rest = route.stops[route.hold_after:]
        if route.hold_until is None:  # waiting for a decision: show how fresh the goods are now
            at = now if now is not None else route.hold_from
            for s in rest:
                etas.append(None)
                quals.append([_item_quality(it, q0, route.loaded_minute, at, cooling, set_c, route.readings) for it, q0 in zip(s.items, s.q0)])
            points += [Waypoint(s.position, None, None) for s in rest]
        else:
            r2 = simulate(rest, route.hold_until, route.hold_position, route.end_position, **sim)
            etas += [r.eta for r in r2.stops]
            quals += [r.qualities for r in r2.stops]
            km += r2.km
            late += r2.late_minutes
            loss += sum(r.loss_rs for r in r2.stops)
            points += [Waypoint(s.position, r.eta, r.eta + config.SERVICE_MINUTES) for s, r in zip(rest, r2.stops)]
            if route.end_position:
                points.append(Waypoint(route.end_position, r2.end_eta, None))
    elif route.end_position:
        points.append(Waypoint(route.end_position, r1.end_eta, None))
    return Schedule(etas, quals, km, late, loss, points)


def _schedule_from(route: PlanRoute, store: Store, ambient: Sequence[float], now: Optional[float], progress: Progress) -> Schedule:
    done = {s.order_id: progress.delivered[s.order_id] for s in route.stops if s.order_id in progress.delivered}
    left = [s for s in route.stops if s.order_id not in done]
    if not done:  # not delivered anything yet: it leaves when loading finished, or (still at the depot) not before now
        start = max(route.start_minute, progress.loaded_at if progress.loaded_at is not None else now if now is not None else route.start_minute)
        return schedule(route.model_copy(update={"start_minute": start}), store, ambient, now)
    # Driven so far: from the start to each delivered stop, in the order they were delivered.
    order = sorted(((done[s.order_id], i, s) for i, s in enumerate(route.stops) if s.order_id in done), key=lambda x: (x[0], x[1]))
    first = Waypoint(route.start_position, None, max(route.start_minute, progress.loaded_at or 0))
    waypoints, km = [first], 0.0
    if route.via:  # a spare truck drove out and took the cargo over before its first delivery
        mins, km = travel(route.start_position, route.via, route.start_minute, store)
        waypoints.append(Waypoint(route.via, route.start_minute + mins, route.start_minute + mins + config.TRANSFER_MINUTES))
    points = [waypoints[-1].position, *[s.position for _, _, s in order]]
    _, km_table = geo.free_flow(points, store)
    km += sum(km_table[i][i + 1] for i in range(len(order)))
    t_last, _, last = order[-1]
    held_before = sum(1 for s in route.stops[: route.hold_after] if s.order_id not in done)
    rest = schedule(route.model_copy(update={"stops": left, "start_position": last.position, "start_minute": t_last, "via": None, "hold_after": held_before}), store, ambient, now)

    set_c = route_set_point(route)
    cooling = Cooling(route.cooling_failed_minute, route.cooling_restored_minute, list(ambient)) if route.cooling_failed_minute is not None else None
    etas: list[Optional[float]] = []
    quals: list[list[float]] = []
    late, loss = rest.late_minutes, rest.loss_rs
    upcoming = iter(zip(rest.etas, rest.qualities))
    for s in route.stops:
        if s.order_id in done:
            t = done[s.order_id]
            qs = [_item_quality(it, q0, route.loaded_minute, t, cooling, set_c, route.readings) for it, q0 in zip(s.items, s.q0)]
            late += max(0.0, round(t) - s.window_until)
            loss += sum(item_value(it) if q < config.ACCEPT_QUALITY else item_value(it) * (q0 - q) / q0 for it, q, q0 in zip(s.items, qs, s.q0))
            etas.append(t)
            quals.append(qs)
        else:
            eta, qs = next(upcoming)
            etas.append(eta)
            quals.append(qs)
    waypoints += [Waypoint(s.position, t, t) for t, _, s in order] + rest.waypoints[1:]
    return Schedule(etas, quals, km + rest.km, late, loss, waypoints)


def expected_cost(route: PlanRoute, store: Store, ambient: Sequence[float], progress: Optional[Progress] = None) -> float:
    """Cost of a route; a truck still waiting for a decision is assumed repaired after the usual time."""
    if route.hold_position is not None and route.hold_until is None and route.hold_after < len(route.stops):
        route = route.model_copy(update={"hold_until": (route.hold_from or route.start_minute) + config.EXPECTED_REPAIR_HOURS * 60})
    return schedule(route, store, ambient, progress=progress).cost


def is_late(eta: float, window_until: float) -> bool:
    return round(eta) > window_until


def resequence(stops: Sequence[PlanStop], start_minute: float, start_position: LatLng, store: Store, set_c: float, slowdown: float = 1.0,
               warm_factor: float = 1.0) -> list[PlanStop]:
    """Best order for the remaining stops of one truck (open route, solved with OR-Tools)."""
    if len(stops) < 2:
        return list(stops)
    points = [start_position, *[s.position for s in stops]]
    minutes, km = geo.free_flow(points, store)
    factor = geo.traffic_factor(start_minute) * slowdown
    value = [0.0] + [sum(item_value(it) * quality.k_ref_per_hour(it.half_life_hours) / 60.0 for it in s.items) * warm_factor for s in stops]
    inp = vrp.VrpInput(km=km, minutes=[[m * factor for m in row] for row in minutes], service=[0.0] + [config.SERVICE_MINUTES] * len(stops),
                       windows=[(0, 24 * 60)] + [(s.window_from, s.window_until) for s in stops], load=[0.0] * len(points), capacity=[1e6],
                       cost_per_km=config.COST_PER_KM, cost_per_late_minute=config.COST_PER_LATE_MINUTE, value_per_minute=value,
                       return_to_start=False, start_minute=start_minute)
    routes = vrp.solve(inp, config.RESEQUENCE_SECONDS)
    if not routes or len(routes[0]) != len(stops):
        return list(stops)
    return [stops[i - 1] for i in routes[0]]


# ---------------- The morning plan
def _where(k: int, n: int) -> str:
    """Where a stop's goods go in the truck: the first stop's by the doors, the last stop's at the front."""
    if n == 1 or k == 0:
        return "by the doors"
    if k == n - 1:
        return "front"
    return "middle" if k <= n // 2 else "rear"


def plan_key(orders: Sequence[Order], trucks: Sequence[Truck], day: dt.date, products: Sequence[Product] = ()) -> str:
    """Changes whenever the orders, trucks, products added by the office or day change, so the plan is rebuilt only then."""
    body = (day.isoformat() + "#" + "|".join(o.model_dump_json() for o in orders) + "#" + "|".join(t.model_dump_json() for t in trucks)
            + "#" + "|".join(p.model_dump_json() for p in products))
    return hashlib.sha1(body.encode()).hexdigest()


def depot_position(store: Store) -> LatLng:
    return geo.locate(config.DEPOT_PLACE, store) or (13.0285, 77.5201)


def build(orders: Sequence[Order], trucks: Sequence[Truck], day: dt.date, store: Store, products, earliest: float = 0) -> StoredPlan:
    """Plans `orders` on `trucks`. The trucks leave the depot at the dispatch time, or at `earliest` if that is later
    (a plan made during the day starts from now, not from the morning)."""
    depot = depot_position(store)
    ambient = geo.hourly_temperature(depot, day, store)
    dispatch_min = max(minute_of(config.DISPATCH_TIME), round(earliest))
    dispatch = dt.datetime.combine(day, dt.time()) + dt.timedelta(minutes=dispatch_min)
    fleet = [t for t in trucks if t.available_today and not t.spare]
    unplanned: list[str] = []
    stale: list[StaleGoods] = []

    # One stop per order, truck type and group of goods that may travel together: a delivery mixing frozen and chilled
    # goods needs two trucks, and so does one mixing goods that must be kept apart (e.g. apples and spinach).
    nodes: list[tuple[Order, TruckType, list[OrderItem]]] = []
    for o in orders:
        if o.position is None:
            unplanned.append(f"{o.shop}: could not find “{o.drop}” on the map.")
            continue
        groups: dict[str, list[list[OrderItem]]] = {}
        for it in o.items:
            q0 = starting_quality(it, o.packed_on, dispatch)
            if q0 < config.ACCEPT_QUALITY:
                stale.append(StaleGoods(order_id=o.id, shop=o.shop, product=it.product, freshness=round(q0, 3), planned=o.deliver_anyway))
                if not o.deliver_anyway:
                    continue
            kind = catalogue.truck_type_for(it.storage_min_c, it.storage_max_c)
            if kind is None:
                unplanned.append(f"{o.shop}: {catalogue.no_truck_reason(it.product, it.storage_min_c, it.storage_max_c)}.")
                continue
            same_type = groups.setdefault(kind, [])
            home = next((g for g in same_type if not any(catalogue.conflicts(it, x, products) for x in g)), None)
            if home is None:
                same_type.append([it])
            else:
                home.append(it)
        for ttype, parts in groups.items():
            trucks_of_type = [t for t in fleet if t.type == ttype]
            for items in parts:
                what = ", ".join(i.product for i in items)
                if not trucks_of_type:
                    unplanned.append(f"{o.shop}: no {catalogue.truck_phrase(ttype)} is available today for {what}.")
                elif sum(item_load(it) for it in items) > max(t.capacity for t in trucks_of_type):
                    biggest = max(t.capacity for t in trucks_of_type)
                    unplanned.append(f"{o.shop}: {what} takes {sum(item_load(it) for it in items):g} crates, more than the biggest "
                                     f"{catalogue.truck_phrase(ttype)} holds ({biggest:g}). Split it into smaller deliveries.")
                else:
                    nodes.append((o, ttype, items))  # type: ignore[arg-type]

    points = [depot, *[o.position for o, _, _ in nodes]]
    geo.refresh_live_traffic(points, store)  # type: ignore[arg-type]  # only with a Google key; otherwise typical traffic is used
    minutes, km = geo.free_flow(points, store)  # type: ignore[arg-type]
    plan_factor = geo.traffic_factor(11 * 60)  # planned on typical late-morning traffic, as in the paper
    loads = [0.0] + [sum(item_load(it) for it in items) for _, _, items in nodes]
    q0s = [[starting_quality(it, o.packed_on, dispatch) for it in items] for o, _, items in nodes]
    value = [0.0] + [sum(item_value(it) * quality.k_ref_per_hour(it.half_life_hours) / 60.0 for it in items) for _, _, items in nodes]
    separate = []
    for a in range(len(nodes)):
        for b in range(a + 1, len(nodes)):
            if nodes[a][1] == nodes[b][1] and any(catalogue.conflicts(x, y, products) for x in nodes[a][2] for y in nodes[b][2]):
                separate.append((a + 1, b + 1))
    inp = vrp.VrpInput(km=km, minutes=[[m * plan_factor for m in row] for row in minutes], service=[0.0] + [config.SERVICE_MINUTES] * len(nodes),
                       windows=[(0, 24 * 60)] + [(minute_of(o.deliver_from), minute_of(o.deliver_until)) for o, _, _ in nodes], load=loads,
                       capacity=[t.capacity for t in fleet], cost_per_km=config.COST_PER_KM, cost_per_late_minute=config.COST_PER_LATE_MINUTE,
                       value_per_minute=value, allowed={i + 1: [v for v, t in enumerate(fleet) if t.type == nodes[i][1]] for i in range(len(nodes))},
                       separate=separate, start_minute=dispatch_min, balance_per_minute=config.BALANCE_PER_MINUTE, drop_cost=1e6,
                       max_work_minutes=config.MAX_WORK_HOURS * 60, max_span_minutes=config.MAX_SPREAD_HOURS * 60)
    solution = vrp.solve(inp, config.PLAN_SECONDS) if nodes and fleet else None
    solution = solution or [[] for _ in fleet]

    visited = {i for r in solution for i in r}
    for i, (o, ttype, items) in enumerate(nodes, start=1):
        if i in visited:
            continue
        what = ", ".join(it.product for it in items)
        clash = _clash_with_planned(i, nodes, separate, visited, products)
        if clash:
            other, reason = clash
            unplanned.append(f"{o.shop}: {what} cannot share a truck with {other[0].shop}'s {', '.join(x.product for x in other[2])} ({reason}), "
                             f"and no other {catalogue.truck_phrase(ttype)} is free. Add a truck or move one delivery to another day.")
        else:
            unplanned.append(f"{o.shop}: {what} did not fit. The trucks are full, or cannot reach it within its delivery time "
                             f"and the drivers' working day ({config.MAX_WORK_HOURS:g} hours of work).")

    routes: list[PlanRoute] = []
    for v, (truck, seq) in enumerate(zip(fleet, solution)):
        stops = []
        for k, i in enumerate(seq):
            o, _, items = nodes[i - 1]
            stops.append(PlanStop(order_id=o.id, shop=o.shop, area=o.drop.split(",")[-1].strip(), address=o.drop, position=o.position, items=items,  # type: ignore[arg-type]
                                  where=[_where(k, len(seq))] * len(items), window_from=minute_of(o.deliver_from), window_until=minute_of(o.deliver_until), eta=0, q0=q0s[i - 1]))
        if not stops:
            continue
        route = PlanRoute(truck_id=truck.id, truck_type=truck.type, driver=truck.driver, color=config.ROUTE_COLORS[v % len(config.ROUTE_COLORS)],
                          capacity=truck.capacity, loaded_minute=dispatch_min, start_minute=dispatch_min, start_position=depot, stops=stops, end_position=depot)
        set_etas(route, schedule(route, store, ambient))
        routes.append(route)
    cost = sum(expected_cost(r, store, ambient) for r in routes)
    return StoredPlan(date=day.isoformat(), key=plan_key(orders, trucks, day), depot=depot, planned_cost=round(cost), routes=routes, unplanned=unplanned,
                      checks=_checks(nodes, separate, products), stale=stale)


def set_etas(route: PlanRoute, sched: Schedule) -> None:
    for s, eta in zip(route.stops, sched.etas):
        s.eta = eta if eta is not None else -1


def _clash_with_planned(i, nodes, separate, visited, products):
    """The planned delivery that a left-out one must not travel with, and why; None if that is not the cause."""
    for a, b in separate:
        if i not in (a, b):
            continue
        j = b if a == i else a
        if j not in visited:
            continue
        for x in nodes[i - 1][2]:
            for y in nodes[j - 1][2]:
                reasons = [r for r in catalogue.conflicts(x, y, products) if not r.startswith("they need different")]
                if reasons:
                    return nodes[j - 1], reasons[0]
    return None


def _checks(nodes, separate, products) -> list[str]:
    """Plain sentences for what the plan guarantees, built from the constraints actually used."""
    out = []
    types = {t for _, t, _ in nodes}
    if "frozen" in types:
        out.append("Frozen goods are only on frozen trucks.")
    if "cool" in types:
        out.append("Mangoes, bananas and other cold-sensitive fruit are on a cool truck, not a cold one.")
    seen = set()
    for a, b in separate:
        for x in nodes[a - 1][2]:
            for y in nodes[b - 1][2]:
                for r in catalogue.conflicts(x, y, products):
                    if r not in seen and not r.startswith("they need different"):
                        seen.add(r)
                        out.append(f"Kept on different trucks where {r}.")
    out.append("No truck carries more than it holds.")
    out.append(f"No driver works more than {config.MAX_WORK_HOURS:g} hours or is out more than {config.MAX_SPREAD_HOURS:g} hours.")
    out.append("Goods that spoil fastest weigh most in the stop order.")
    return out
