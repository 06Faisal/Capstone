"""Builds the day's plan and works out arrival times, freshness and cost for any order of stops.

The same `simulate` is used for the morning plan and for every recovery option, so all figures the
dispatcher compares are worked out the same way (paper, Section III-D).
"""
import datetime as dt
import hashlib
import time
from dataclasses import dataclass, field
from typing import Optional, Sequence

from pydantic import PrivateAttr

from . import catalogue, config, geo, quality, vrp
from .models import LatLng, Model, Order, OrderItem, Prices, Product, StaleGoods, StopKind, Truck, TruckType
from .store import Store


def minute_of(hhmm: str) -> int:
    """Minutes into the operating day: from midnight, with times before DAY_STARTS_AT counted after 24:00
    (with the day starting at 04:00, "01:30" is 1530, after "23:00" at 1380)."""
    h, m = hhmm.split(":")
    minute = int(h) * 60 + int(m)
    return minute + 24 * 60 if minute < config.DAY_START_MINUTE else minute


def hhmm(minute: float) -> str:
    m = int(round(minute)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------- What is stored
class PlanStop(Model):
    order_id: str
    kind: StopKind = "drop"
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

    @property
    def key(self) -> str:
        """The stop's id, unique on a truck: the order's id for the drop, "<order id>-collect" for collecting it first."""
        return self.order_id if self.kind == "drop" else f"{self.order_id}-collect"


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
    base: str = ""  # the depot it starts and ends at (empty: the main depot)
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

    def cost(self, r: "Rates") -> float:
        return self.km * r.per_km + self.late_minutes * r.per_late_minute + sum(s.loss_rs for s in self.stops)


@dataclass(frozen=True)
class Rates:
    """How the planner weighs distance, lateness and lost freshness against each other. Without prices from the office these
    are only weights (config.COST_PER_KM and the rest) and no money is shown; with all three prices entered they are ₹."""
    per_km: float
    per_late_minute: float
    per_crate: float
    priced: bool = False


DEFAULT_RATES = Rates(config.COST_PER_KM, config.COST_PER_LATE_MINUTE, config.VALUE_PER_LOAD_UNIT)
_rates_cache: dict[int, tuple[float, Rates]] = {}


def rates(store: Optional[Store]) -> Rates:
    """The office's prices (Prices, kept under settings/prices) where entered, the planner's own weights elsewhere.
    Read at most every few seconds: the planner asks for them many times while comparing options."""
    if store is None:
        return DEFAULT_RATES
    now = time.monotonic()
    hit = _rates_cache.get(id(store))
    if hit and now - hit[0] < 5:
        return hit[1]
    p = store.get("settings", "prices", Prices)
    r = DEFAULT_RATES if p is None else Rates(
        per_km=p.per_km if p.per_km is not None else config.COST_PER_KM,
        per_late_minute=p.per_late_minute if p.per_late_minute is not None else config.COST_PER_LATE_MINUTE,
        per_crate=p.per_crate if p.per_crate is not None else config.VALUE_PER_LOAD_UNIT,
        priced=p.per_km is not None and p.per_late_minute is not None and p.per_crate is not None)
    _rates_cache[id(store)] = (now, r)
    return r


def forget_rates() -> None:
    _rates_cache.clear()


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


def collected_here(route: "PlanRoute") -> set[str]:
    """Orders this truck collects on the way (instead of loading them at its depot)."""
    return {s.order_id for s in route.stops if s.kind == "collect"}


def needs_loading(route: "PlanRoute") -> bool:
    """Whether the truck loads anything at its depot: not a spare taking cargo over, and not only goods collected on the way."""
    collected = collected_here(route)
    return route.via is None and any(s.kind == "drop" and s.order_id not in collected for s in route.stops)


def alarm_limit(truck_type: TruckType, items: Sequence[OrderItem]) -> float:
    """Above this reading the goods on board are too warm: the warmest temperature they all accept, plus a small margin
    (none for medicines, where any reading above their range is an excursion)."""
    if not items:
        return config.TRUCK_RANGE[truck_type][1] + config.ALARM_MARGIN_C
    margin = 0.0 if any(it.category == "vaccines and medicines" for it in items) else config.ALARM_MARGIN_C
    return min(it.storage_max_c for it in items) + margin


def item_load(it: OrderItem) -> float:
    return it.quantity * config.LOAD_PER_UNIT[it.unit]


def item_value(it: OrderItem, r: Optional["Rates"] = None) -> float:
    return item_load(it) * (r or DEFAULT_RATES).per_crate


def starting_quality(it: OrderItem, packed_on: dt.date, dispatch: dt.datetime) -> float:
    """Freshness at dispatch, from how long ago it was packed (kept at its storage temperature since)."""
    packed = dt.datetime.combine(packed_on, dt.time())
    age_h = max(0.0, (dispatch - packed).total_seconds() / 3600.0)
    return quality.quality_after(1.0, it.half_life_hours, age_h)


# A door opening: (minute the doors opened, minutes they stayed open, outside temperature then).
Door = tuple[float, float, float]


def _door_factor(it: OrderItem, depart: float, arrive: float, set_c: float, doors: Sequence[Door]) -> float:
    """What the door openings on the way (at earlier stops, and loading) take off this product's freshness by `arrive`."""
    store_c = quality.storage_temp(it.storage_min_c, it.storage_max_c)
    x = sum(quality.door_exposure(it.half_life_hours, store_c, set_c, amb, mins, until=arrive - opened)
            for opened, mins, amb in doors if depart - mins - 0.5 <= opened < arrive)
    return pow(2.718281828459045, -x)


def _item_quality(it: OrderItem, q0: float, depart: float, arrive: float, cooling: Optional[Cooling], set_c: float,
                  readings: Sequence[tuple[float, float]] = (), doors: Sequence[Door] = ()) -> float:
    """Quality on arrival. Cargo sits at its storage temperature, plus however much warmer than the truck's set temperature
    the driver's latest reading was; after a cooling failure it warms towards the outside temperature. Every time the doors
    open on the way (at earlier stops) the goods warm a little and cool back (quality.door_exposure)."""
    return _item_quality_closed(it, q0, depart, arrive, cooling, set_c, readings) * (_door_factor(it, depart, arrive, set_c, doors) if doors else 1.0)


def _item_quality_closed(it: OrderItem, q0: float, depart: float, arrive: float, cooling: Optional[Cooling], set_c: float,
                         readings: Sequence[tuple[float, float]] = ()) -> float:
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
             depart_minute: Optional[float] = None, readings: Sequence[tuple[float, float]] = (),
             ambient: Optional[Sequence[float]] = None, doors: Sequence[Door] = ()) -> RouteResult:
    """Drive the stops in this order from `start_position` at `start_minute` with time-of-day traffic, and report what happens.
    `doors`: openings that already happened; with `ambient` (outside °C by hour), each stop opens the doors for DOOR_MINUTES."""
    doors = list(doors)
    r = rates(store)
    points = [start_position, *[s.position for s in stops]] + ([end_position] if end_position else [])
    minutes, km = geo.free_flow(points, store)
    t, prev, results, late_total, dist = start_minute, 0, [], 0.0, 0.0
    depart = depart_minute if depart_minute is not None else start_minute
    for i, s in enumerate(stops, start=1):
        factor = geo.traffic_factor(t) * (slowdown if slowdown_from is not None and t >= slowdown_from else 1.0)
        arrive = max(t + minutes[prev][i] * factor, s.window_from)
        dist += km[prev][i]
        late = max(0.0, round(arrive) - s.window_until)
        qs = [_item_quality(it, q0, depart, arrive, cooling, set_c, readings, doors) for it, q0 in zip(s.items, s.q0)]
        loss = sum(item_value(it, r) if q < config.ACCEPT_QUALITY else item_value(it, r) * (q0 - q) / q0 for it, q, q0 in zip(s.items, qs, s.q0))
        results.append(StopResult(arrive, late, qs, loss))
        late_total += late
        if ambient is not None and config.DOOR_MINUTES > 0:
            doors.append((arrive, config.DOOR_MINUTES, ambient[int(arrive // 60) % 24]))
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
    rates: Rates = DEFAULT_RATES
    value_rs: float = 0.0  # what all the goods on this route are worth (same scale as loss_rs)

    @property
    def cost(self) -> float:
        """The planner's score: in ₹ when the office entered prices (rates.priced), otherwise only for comparing."""
        return self.km * self.rates.per_km + self.late_minutes * self.rates.per_late_minute + self.loss_rs

    @property
    def lost_share(self) -> float:
        """Share of the goods' value lost to lower freshness on the way (0 to 1)."""
        return self.loss_rs / self.value_rs if self.value_rs else 0.0


@dataclass
class Progress:
    """What has really happened on a route so far, so times shown follow the truck and not only the plan."""
    loaded_at: Optional[float] = None  # when loading at the depot finished; None: not loaded yet
    delivered: dict[str, float] = field(default_factory=dict)  # stop key (PlanStop.key) -> minute it was done
    door_minutes: dict[str, float] = field(default_factory=dict)  # stop key -> how long the doors were open there


def schedule(route: PlanRoute, store: Store, ambient: Sequence[float], now: Optional[float] = None, progress: Optional[Progress] = None,
             doors: Sequence[Door] = ()) -> Schedule:
    """Work out a route. Used for the morning plan, the live view and every recovery option, so all figures match.
    With `progress`, delivered stops keep their real times and the rest is worked out from the last delivery
    (or from the real loading time, or from now if the truck has not left yet)."""
    if progress is not None and (progress.delivered or route.via is None):
        return _schedule_from(route, store, ambient, now, progress)
    set_c = route_set_point(route)
    cooling = Cooling(route.cooling_failed_minute, route.cooling_restored_minute, list(ambient)) if route.cooling_failed_minute is not None else None
    sim = dict(store=store, set_c=set_c, cooling=cooling, slowdown_from=route.slowdown_from, slowdown=route.slowdown, depart_minute=route.loaded_minute,
               readings=route.readings, ambient=ambient, doors=doors)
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
                quals.append([_item_quality(it, q0, route.loaded_minute, at, cooling, set_c, route.readings, doors) for it, q0 in zip(s.items, s.q0)])
            points += [Waypoint(s.position, None, None) for s in rest]
        else:
            sim["doors"] = [*doors, *((r.eta, config.DOOR_MINUTES, ambient[int(r.eta // 60) % 24]) for r in r1.stops if config.DOOR_MINUTES > 0)]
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
    r = rates(store)
    return Schedule(etas, quals, km, late, loss, points, r, _route_value(route, r))


def _route_value(route: PlanRoute, r: Rates) -> float:
    return sum(item_value(it, r) for s in route.stops if s.kind == "drop" for it in s.items)


def _schedule_from(route: PlanRoute, store: Store, ambient: Sequence[float], now: Optional[float], progress: Progress) -> Schedule:
    done = {s.key: progress.delivered[s.key] for s in route.stops if s.key in progress.delivered}
    left = [s for s in route.stops if s.key not in done]
    if not done:  # not delivered anything yet: it leaves when loading finished, or (still at the depot) not before now
        start = max(route.start_minute, progress.loaded_at if progress.loaded_at is not None else now if now is not None else route.start_minute)
        return schedule(route.model_copy(update={"start_minute": start}), store, ambient, now)
    # The doors really opened at each stop done so far, for as long as the driver's timer says (it ended when the stop was confirmed).
    doors: list[Door] = []
    for key, t in done.items():
        mins = progress.door_minutes.get(key, config.DOOR_MINUTES)
        if mins > 0:
            doors.append((t - mins, mins, ambient[int((t - mins) // 60) % 24]))
    # Driven so far: from the start to each delivered stop, in the order they were delivered.
    order = sorted(((done[s.key], i, s) for i, s in enumerate(route.stops) if s.key in done), key=lambda x: (x[0], x[1]))
    first = Waypoint(route.start_position, None, max(route.start_minute, progress.loaded_at or 0))
    waypoints, km = [first], 0.0
    if route.via:  # a spare truck drove out and took the cargo over before its first delivery
        mins, km = travel(route.start_position, route.via, route.start_minute, store)
        waypoints.append(Waypoint(route.via, route.start_minute + mins, route.start_minute + mins + config.TRANSFER_MINUTES))
    points = [waypoints[-1].position, *[s.position for _, _, s in order]]
    _, km_table = geo.free_flow(points, store)
    km += sum(km_table[i][i + 1] for i in range(len(order)))
    t_last, _, last = order[-1]
    held_before = sum(1 for s in route.stops[: route.hold_after] if s.key not in done)
    rest = schedule(route.model_copy(update={"stops": left, "start_position": last.position, "start_minute": t_last, "via": None, "hold_after": held_before}), store, ambient, now,
                    doors=doors)

    set_c = route_set_point(route)
    cooling = Cooling(route.cooling_failed_minute, route.cooling_restored_minute, list(ambient)) if route.cooling_failed_minute is not None else None
    etas: list[Optional[float]] = []
    quals: list[list[float]] = []
    late, loss = rest.late_minutes, rest.loss_rs
    upcoming = iter(zip(rest.etas, rest.qualities))
    for s in route.stops:
        if s.key in done:
            t = done[s.key]
            qs = [_item_quality(it, q0, route.loaded_minute, t, cooling, set_c, route.readings, [d for d in doors if d[0] + d[1] < t - 0.5])
                  for it, q0 in zip(s.items, s.q0)]
            late += max(0.0, round(t) - s.window_until)
            loss += sum(item_value(it, rest.rates) if q < config.ACCEPT_QUALITY else item_value(it, rest.rates) * (q0 - q) / q0 for it, q, q0 in zip(s.items, qs, s.q0))
            etas.append(t)
            quals.append(qs)
        else:
            eta, qs = next(upcoming)
            etas.append(eta)
            quals.append(qs)
    waypoints += [Waypoint(s.position, t, t) for t, _, s in order] + rest.waypoints[1:]
    return Schedule(etas, quals, km + rest.km, late, loss, waypoints, rest.rates, _route_value(route, rest.rates))


def expected_schedule(route: PlanRoute, store: Store, ambient: Sequence[float], progress: Optional[Progress] = None) -> Schedule:
    """A route worked out to the end of the day; a truck still waiting for a decision is assumed repaired after the usual time."""
    if route.hold_position is not None and route.hold_until is None and route.hold_after < len(route.stops):
        route = route.model_copy(update={"hold_until": (route.hold_from or route.start_minute) + config.EXPECTED_REPAIR_HOURS * 60})
    return schedule(route, store, ambient, progress=progress)


def expected_cost(route: PlanRoute, store: Store, ambient: Sequence[float], progress: Optional[Progress] = None) -> float:
    return expected_schedule(route, store, ambient, progress).cost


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
    r = rates(store)
    value = [0.0] + [sum(item_value(it, r) * quality.k_ref_per_hour(it.half_life_hours) / 60.0 for it in s.items) * warm_factor for s in stops]
    drop_at = {s.order_id: i for i, s in enumerate(stops, start=1) if s.kind == "drop"}
    pairs = [(i, drop_at[s.order_id]) for i, s in enumerate(stops, start=1) if s.kind == "collect" and s.order_id in drop_at]
    inp = vrp.VrpInput(km=km, minutes=[[m * factor for m in row] for row in minutes], service=[0.0] + [config.SERVICE_MINUTES] * len(stops),
                       windows=[(0, vrp.HORIZON)] + [(s.window_from, s.window_until) for s in stops], load=[0.0] * len(points), capacity=[1e6],
                       cost_per_km=r.per_km, cost_per_late_minute=r.per_late_minute, value_per_minute=value,
                       return_to_start=False, start_minute=start_minute, pairs=pairs)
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


def plan_key(orders: Sequence[Order], trucks: Sequence[Truck], day: dt.date, products: Sequence[Product] = (), prices: Optional[Prices] = None) -> str:
    """Changes whenever the orders, trucks, products added by the office, its prices or the day change, so the plan is rebuilt only then."""
    body = (day.isoformat() + "#" + "|".join(o.model_dump_json() for o in orders) + "#" + "|".join(t.model_dump_json() for t in trucks)
            + "#" + "|".join(p.model_dump_json() for p in products) + ("#" + prices.model_dump_json() if prices else ""))
    return hashlib.sha1(body.encode()).hexdigest()


def depot_position(store: Store) -> LatLng:
    return geo.locate(config.DEPOT_PLACE, store) or (13.0285, 77.5201)


@dataclass
class _Part:
    """Goods of one order that travel together on one truck. Trucks based where the goods are (`loaders`) load them at
    their depot; when there is none, any truck of the right kind collects them there first."""
    order: Order
    truck_type: TruckType
    items: list[OrderItem]
    source: LatLng = (0.0, 0.0)  # where the goods are: a depot or a supplier's address
    loaders: list[int] = field(default_factory=list)  # vehicles that may load them at their own depot
    drop: int = 0  # node numbers in the solver
    collect: Optional[int] = None


def _home(truck: Truck, depot: LatLng) -> LatLng:
    return truck.base_position or depot


def build(orders: Sequence[Order], trucks: Sequence[Truck], day: dt.date, store: Store, products, earliest: float = 0, live_traffic: bool = True) -> StoredPlan:
    """Plans `orders` on `trucks`. Each truck leaves its depot at the dispatch time, or at `earliest` if that is later
    (a plan made during the day starts from now, not from the morning). Goods to be collected elsewhere are collected
    by the same truck before it drops them. Without `live_traffic` (a draft for a later day) the usual traffic is used."""
    depot = depot_position(store)
    ambient = geo.hourly_temperature(depot, day, store)
    dispatch_min = max(minute_of(config.DISPATCH_TIME), round(earliest))
    dispatch = dt.datetime.combine(day, dt.time()) + dt.timedelta(minutes=dispatch_min)
    fleet = [t for t in trucks if t.available_today and not t.spare]
    unplanned: list[str] = []
    stale: list[StaleGoods] = []

    # One drop per order, truck type and group of goods that may travel together: a delivery mixing frozen and chilled
    # goods needs two trucks, and so does one mixing goods that must be kept apart (e.g. apples and spinach).
    parts: list[_Part] = []
    for o in orders:
        if o.position is None:
            unplanned.append(f"{o.shop}: could not find “{o.drop}” on the map.")
            continue
        if not o.pickup_found:
            unplanned.append(f"{o.shop}: could not find the pick-up address “{o.pickup}” on the map.")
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
        for ttype, groups_of_type in groups.items():
            trucks_of_type = [t for t in fleet if t.type == ttype]
            for items in groups_of_type:
                what = ", ".join(i.product for i in items)
                if not trucks_of_type:
                    unplanned.append(f"{o.shop}: no {catalogue.truck_phrase(ttype)} is available today for {what}.")
                elif sum(item_load(it) for it in items) > max(t.capacity for t in trucks_of_type):
                    biggest = max(t.capacity for t in trucks_of_type)
                    unplanned.append(f"{o.shop}: {what} takes {sum(item_load(it) for it in items):g} crates, more than the biggest "
                                     f"{catalogue.truck_phrase(ttype)} holds ({biggest:g}). Split it into smaller deliveries.")
                else:
                    parts.append(_Part(o, ttype, items))  # type: ignore[arg-type]

    # Solver nodes: the depots trucks start from, then a collection (if any) and a drop for each part.
    bases = list(dict.fromkeys(_home(t, depot) for t in fleet))  # only depots a truck starts from (a solver node nobody starts at would be a stop)
    points: list[LatLng] = list(bases)
    for p in parts:
        p.source = p.order.pickup_position or depot
        p.loaders = [v for v, t in enumerate(fleet) if t.type == p.truck_type and _home(t, depot) == p.source]
        if not p.loaders:  # no truck of this kind is based where the goods are: one collects them there
            p.collect = len(points)
            points.append(p.source)
        p.drop = len(points)
        points.append(p.order.position)  # type: ignore[arg-type]
    by_node = {n: (p, kind) for p in parts for n, kind in ((p.drop, "drop"), (p.collect, "collect")) if n is not None}
    nodes = range(len(bases), len(points))

    if live_traffic:
        geo.refresh_live_traffic(points, store)  # only with a Google key; otherwise typical traffic is used
    minutes, km = geo.free_flow(points, store)
    load = [0.0] * len(points)
    r = rates(store)
    value = [0.0] * len(points)
    windows = [(0.0, float(vrp.HORIZON))] * len(points)
    for n in nodes:
        p, kind = by_node[n]
        crates = sum(item_load(it) for it in p.items)
        load[n] = crates if kind == "collect" else -crates  # on board rises where collected, falls where dropped
        until = minute_of(p.order.deliver_until)
        if kind == "collect":  # the supplier's hours, and in time for the delivery
            o = p.order
            windows[n] = (float(minute_of(o.collect_from)) if o.collect_from else 0.0, float(min(until, minute_of(o.collect_until))) if o.collect_until else until)
        else:
            windows[n] = (minute_of(p.order.deliver_from), until)
        if kind == "drop":
            value[n] = sum(item_value(it, r) * quality.k_ref_per_hour(it.half_life_hours) / 60.0 for it in p.items)
    # Travel to each stop is slowed by the usual traffic around the time it is due (so night deliveries are as quick as
    # they really are): the slower of that hour and the hour before, as the trip may start before traffic eases.
    due = [max(windows[n][0], dispatch_min) if n >= len(bases) else dispatch_min for n in range(len(points))]
    slow = [max(geo.traffic_factor(t), geo.traffic_factor(t - 60)) for t in due]
    plan_minutes = [[minutes[i][j] * (slow[j] if j >= len(bases) else slow[i]) for j in range(len(points))] for i in range(len(points))]
    separate = []
    for a in range(len(parts)):
        for b in range(a + 1, len(parts)):
            if parts[a].truck_type == parts[b].truck_type and any(catalogue.conflicts(x, y, products) for x in parts[a].items for y in parts[b].items):
                separate.append((parts[a].drop, parts[b].drop))  # a collection always rides with its own drop
    inp = vrp.VrpInput(km=km, minutes=plan_minutes, service=[0.0 if n < len(bases) else config.SERVICE_MINUTES for n in range(len(points))],
                       windows=windows, load=load, capacity=[t.capacity for t in fleet], cost_per_km=r.per_km, cost_per_late_minute=r.per_late_minute,
                       value_per_minute=value, allowed={n: by_node[n][0].loaders or [v for v, t in enumerate(fleet) if t.type == by_node[n][0].truck_type] for n in nodes},
                       separate=separate, start_minute=dispatch_min, balance_per_minute=config.BALANCE_PER_MINUTE, drop_cost=1e6,
                       max_work_minutes=config.MAX_WORK_HOURS * 60, max_span_minutes=config.MAX_SPREAD_HOURS * 60,
                       starts=[bases.index(_home(t, depot)) for t in fleet], pairs=[(p.collect, p.drop) for p in parts if p.collect is not None],
                       flexible_start=True)
    solved = vrp.solve_with_times(inp, config.PLAN_SECONDS) if parts and fleet else None
    solution, departures = solved or ([[] for _ in fleet], [float(dispatch_min)] * len(fleet))

    visited = {n for r in solution for n in r}
    for p in parts:
        if p.drop in visited:
            continue
        what = ", ".join(it.product for it in p.items)
        clash = _clash_with_planned(p, parts, separate, visited, products)
        if clash:
            other, reason = clash
            unplanned.append(f"{p.order.shop}: {what} cannot share a truck with {other.order.shop}'s {', '.join(x.product for x in other.items)} ({reason}), "
                             f"and no other {catalogue.truck_phrase(p.truck_type)} is free. Add a truck or move one delivery to another day.")
        else:
            unplanned.append(f"{p.order.shop}: {what} did not fit. The trucks are full, or cannot reach it within its delivery time "
                             f"and the drivers' working day ({config.MAX_WORK_HOURS:g} hours of work).")

    routes: list[PlanRoute] = []
    for v, (truck, seq, leaves) in enumerate(zip(fleet, solution, departures)):
        drops_from_depot = [n for n in seq if by_node[n][1] == "drop" and by_node[n][0].collect is None]
        stops = []
        for n in seq:
            p, kind = by_node[n]
            o = p.order
            q0 = [starting_quality(it, o.packed_on, dispatch) for it in p.items]
            if kind == "collect":
                where = ["by the doors"] * len(p.items)  # collected on the way: last in, so by the doors
                stops.append(PlanStop(order_id=o.id, kind="collect", shop=o.shop, area=o.pickup.split(",")[-1].strip(), address=o.pickup, position=p.source,
                                      items=p.items, where=where, window_from=round(windows[n][0]), window_until=round(windows[n][1]), eta=0, q0=q0))
            else:
                k = drops_from_depot.index(n) if n in drops_from_depot else 0
                where = [_where(k, len(drops_from_depot)) if p.collect is None else "by the doors"] * len(p.items)
                stops.append(PlanStop(order_id=o.id, shop=o.shop, area=o.drop.split(",")[-1].strip(), address=o.drop, position=o.position, items=p.items,  # type: ignore[arg-type]
                                      where=where, window_from=minute_of(o.deliver_from), window_until=minute_of(o.deliver_until), eta=0, q0=q0))
        if not stops:
            continue
        home = _home(truck, depot)
        route = PlanRoute(truck_id=truck.id, truck_type=truck.type, driver=truck.driver, color=config.ROUTE_COLORS[v % len(config.ROUTE_COLORS)],
                          capacity=truck.capacity, loaded_minute=dispatch_min, start_minute=max(dispatch_min, leaves), start_position=home, stops=stops, end_position=home,
                          base=truck.base if truck.base_position else "")
        set_etas(route, schedule(route, store, ambient))
        routes.append(route)
    cost = sum(expected_cost(r, store, ambient) for r in routes)
    return StoredPlan(date=day.isoformat(), key=plan_key(orders, trucks, day), depot=depot, planned_cost=round(cost), routes=routes, unplanned=unplanned,
                      checks=_checks(parts, separate, products), stale=stale)


def _clash_with_planned(part: "_Part", parts: Sequence["_Part"], separate, visited, products):
    """The planned delivery that a left-out one must not travel with, and why; None if that is not the cause."""
    by_drop = {p.drop: p for p in parts}
    for a, b in separate:
        if part.drop not in (a, b):
            continue
        other = by_drop[b if a == part.drop else a]
        if other.drop not in visited:
            continue
        for x in part.items:
            for y in other.items:
                reasons = [r for r in catalogue.conflicts(x, y, products) if not r.startswith("they need different")]
                if reasons:
                    return other, reasons[0]
    return None


def _checks(parts: Sequence["_Part"], separate, products) -> list[str]:
    """Plain sentences for what the plan guarantees, built from the constraints actually used."""
    out = []
    types = {p.truck_type for p in parts}
    if "frozen" in types:
        out.append("Frozen goods are only on frozen trucks.")
    if "cool" in types:
        out.append("Mangoes, bananas and other cold-sensitive fruit are on a cool truck, not a cold one.")
    by_drop = {p.drop: p for p in parts}
    seen = set()
    for a, b in separate:
        for x in by_drop[a].items:
            for y in by_drop[b].items:
                for r in catalogue.conflicts(x, y, products):
                    if r not in seen and not r.startswith("they need different"):
                        seen.add(r)
                        out.append(f"Kept on different trucks where {r}.")
    out.append("Goods are loaded only by trucks based at the depot that holds them; other trucks collect them there first.")
    if any(p.collect is not None for p in parts):
        out.append("Goods collected on the way are collected by the truck that delivers them, before it delivers them.")
    out.append("No truck carries more than it holds at any point of its route.")
    out.append(f"No driver works more than {config.MAX_WORK_HOURS:g} hours or is out more than {config.MAX_SPREAD_HOURS:g} hours.")
    out.append("Goods that spoil fastest weigh most in the stop order.")
    return out


def set_etas(route: PlanRoute, sched: Schedule) -> None:
    for s, eta in zip(route.stops, sched.etas):
        s.eta = eta if eta is not None else -1
