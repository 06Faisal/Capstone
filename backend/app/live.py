"""Turns the stored plan into what the screens show at a given time: where each truck is, which stops are done,
arrival times, freshness and the road drawn so far and still to drive."""
import datetime as dt
import math
from typing import Optional, Sequence

from . import config, geo, quality
from .models import Conditions, Depot, DoorEffect, Gps, LatLng, Model, Plan, Reading, Route, Stop, StopItem
from .planner import PlanRoute, PlanStop, Progress, Schedule, StoredPlan, alarm_limit, expected_schedule, hhmm, rates, is_late, item_load, needs_loading, route_set_point, schedule
from .planner import minute_of as planner_minute
from .store import Store


class Delivered(Model):
    """A stop the driver confirmed: goods dropped at a shop, or collected for one."""
    truck_id: str
    order_id: str  # the stop's key (PlanStop.key): the order's id for a drop, "<order id>-collect" for a collection
    time: str
    door_minutes: int
    record: dict


def progress_of(done: dict[str, "Delivered"], loaded_at: Optional[str]) -> Progress:
    """What really happened on one truck: when it was loaded and when each delivery was confirmed."""
    return Progress(loaded_at=planner_minute(loaded_at) if loaded_at else None, delivered={oid: planner_minute(d.time) for oid, d in done.items()},
                    door_minutes={oid: float(d.door_minutes) for oid, d in done.items()})


def short_load(done: dict[str, "Delivered"]) -> float:
    """Crates still on board because a shop took less than was sent."""
    total = 0.0
    for d in done.values():
        for line in d.record.get("delivered", []):
            missing = float(line.get("expected", 0)) - float(line.get("delivered", 0))
            if missing > 0 and line.get("unit") in config.LOAD_PER_UNIT:
                total += missing * config.LOAD_PER_UNIT[line["unit"]]
    return total


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def now_minute() -> float:
    """Minutes into the operating day (after midnight, counting on past 24:00 until DAY_STARTS_AT)."""
    if config.FIXED_CLOCK:
        h, m = config.FIXED_CLOCK.split(":")
        minute = int(h) * 60 + int(m)
    else:
        t = dt.datetime.now(IST)
        minute = t.hour * 60 + t.minute
    return minute + 24 * 60 if minute < config.DAY_START_MINUTE else minute


def today() -> dt.date:
    """The operating day: until DAY_STARTS_AT in the morning it is still the day before (its night shift)."""
    return (dt.datetime.now(IST) - dt.timedelta(minutes=config.DAY_START_MINUTE)).date()


def nearest_area(pos: LatLng) -> str:
    return min(geo._localities(), key=lambda p: geo.haversine_km(pos, (p["lat"], p["lon"])))["name"]


def status_of(route: PlanRoute, sched: Schedule, done: set[str], now: float) -> str:
    stuck = route.hold_position is not None and route.hold_from is not None and route.hold_from <= now and (route.hold_until is None or now < route.hold_until)
    cooling_on = route.cooling_failed_minute is not None and route.cooling_failed_minute <= now and (route.cooling_restored_minute is None or now < route.cooling_restored_minute)
    if cooling_on:
        return "Cooling failed"
    if stuck:
        return "Broken down"
    late = any(eta is not None and is_late(eta, s.window_until) for s, eta in zip(route.stops, sched.etas) if s.key not in done)
    return "Running late" if late else "On time"


# ---------------- Position on the map
def _along(path: list[LatLng], fraction: float) -> tuple[list[LatLng], LatLng, list[LatLng]]:
    """Split a road path at a fraction of its length: (driven part, point, part still to drive)."""
    if len(path) < 2:
        return list(path), path[0], list(path)
    seg = [geo.haversine_km(a, b) for a, b in zip(path, path[1:])]
    target, run = sum(seg) * min(1.0, max(0.0, fraction)), 0.0
    for i, d in enumerate(seg):
        if run + d >= target:
            f = (target - run) / d if d else 0.0
            a, b = path[i], path[i + 1]
            p = (round(a[0] + (b[0] - a[0]) * f, 5), round(a[1] + (b[1] - a[1]) * f, 5))
            return [*path[: i + 1], p], p, [p, *path[i + 1:]]
        run += d
    return list(path), path[-1], [path[-1]]


def geometry(sched: Schedule, now: float, store: Store) -> tuple[list[LatLng], LatLng, list[LatLng]]:
    """The road already driven, where the truck is now, and the road still to drive."""
    wps = sched.waypoints
    driven: list[LatLng] = [wps[0].position]
    for i in range(len(wps) - 1):
        a, b = wps[i], wps[i + 1]
        leg = geo.road_shape(a.position, b.position, store)
        if a.leave is None or a.leave == math.inf or now < a.leave:  # still at a
            rest = [p for w in wps[i + 1:] for p in [w.position]]
            return driven, a.position, _remaining(a.position, rest, store)
        if b.arrive is not None and now < b.arrive:  # on the way to b
            frac = (now - a.leave) / max(1e-6, b.arrive - a.leave)
            done, pos, todo = _along(leg, frac)
            return driven + done[1:], pos, todo + _remaining(b.position, [w.position for w in wps[i + 2:]], store)[1:]
        driven += leg[1:]
    return driven, wps[-1].position, [wps[-1].position]


def _remaining(start: LatLng, points: Sequence[LatLng], store: Store) -> list[LatLng]:
    path, prev = [start], start
    for p in points:
        path += geo.road_shape(prev, p, store)[1:]
        prev = p
    return path


# ---------------- Risk
def risk_of(route: PlanRoute, stop, now: float) -> float:
    """Exposure score of a delivery: planned hours from loading to arrival × the fastest spoilage rate among its goods."""
    arrive = stop.eta if stop.eta >= 0 else now
    hours = (arrive - route.loaded_minute) / 60.0
    return max((quality.exposure(it.half_life_hours, hours) for it in stop.items), default=0.0)


# ---------------- What the screens show
def on_board(route: PlanRoute, done: dict[str, "Delivered"]) -> list:
    """The goods on the truck now: not dropped yet, and (for goods collected on the way) already collected."""
    collected = {s.order_id for s in route.stops if s.kind == "collect" and s.key in done}
    from_elsewhere = {s.order_id for s in route.stops if s.kind == "collect"}
    return [s for s in route.stops if s.kind == "drop" and s.key not in done and (s.order_id not in from_elsewhere or s.order_id in collected)]


def view_route(route: PlanRoute, store: Store, ambient: Sequence[float], done: dict[str, Delivered], now: float, gps: Optional[Gps] = None,
               loaded_at: Optional[str] = None, depot_name: str = "") -> Route:
    sched = schedule(route, store, ambient, now, progress_of(done, loaded_at))
    status = status_of(route, sched, set(done), now)
    waiting = status in ("Broken down", "Cooling failed") and route.hold_position is not None
    stops, marked_next = [], False
    set_c = route_set_point(route)
    aboard = on_board(route, done)
    limit = alarm_limit(route.truck_type, [it for s in aboard for it in s.items])
    for n, (s, eta, qs) in enumerate(zip(route.stops, sched.etas, sched.qualities), start=1):
        rec = done.get(s.key)
        if rec:
            st = "done"
        elif waiting:
            st = "waiting"
        elif not marked_next:
            st, marked_next = "next", True
        else:
            st = "later"
        stops.append(Stop(number=n, stop_id=s.key, kind=s.kind, order_id=s.order_id, shop=s.shop, area=s.area, address=s.address, position=s.position,
                          items=[StopItem(name=it.product, quantity=it.quantity, unit=it.unit, where_in_truck=w) for it, w in zip(s.items, s.where)],
                          window_from=hhmm(s.window_from), window_until=hhmm(s.window_until),
                          eta=hhmm(eta) if eta is not None else "Waiting", freshness=quality.label(min(qs)) if qs else "Good", status=st,
                          delivered_at=rec.time if rec else None, door_minutes=rec.door_minutes if rec else None,
                          received_by=rec.record.get("receivedBy") if rec else None, signed=bool(rec and rec.record.get("signed")),
                          late=planner_minute(rec.time) > s.window_until if rec else eta is not None and is_late(eta, s.window_until),
                          risk=round(risk_of(route, s, now), 4), risky=not rec and risk_of(route, s, now) >= config.RISK_LIMIT))
    driven, position, remaining = geometry(sched, now, store)
    if gps is not None:
        gps = gps.model_copy(update={"fresh": 0 <= now - gps.minute <= config.GPS_FRESH_MINUTES})
        if gps.fresh:
            position = gps.position
    cargo = set_c + 0.3
    if status == "Cooling failed":
        cargo = quality.cargo_temp_after_failure(set_c, ambient[int(now // 60) % 24], (now - route.cooling_failed_minute) / 60.0)  # type: ignore[operator]
    past = [c for m, c in route.readings if m <= now]
    if past:  # what the driver read is what the truck is at; after a failure it only warms from there
        cargo = max(cargo, past[-1]) if status == "Cooling failed" else past[-1]
    crates = sum(item_load(it) for s in aboard for it in s.items) + short_load(done)
    nxt = next((s for s in route.stops if s.key not in done), None)
    others = [s for s in aboard if nxt is None or s.key != nxt.key]  # while the doors are open at the next stop, its own goods are leaving
    return Route(truck_id=route.truck_id, truck_type=route.truck_type, driver=route.driver, color=route.color, status=status,  # type: ignore[arg-type]
                 cargo_temp=round(cargo, 1), set_temp=set_c, max_temp=round(limit, 1), km=round(sched.km, 1), loaded_crates=round(crates, 1), capacity=route.capacity,
                 driven=driven, remaining=remaining, position=position, gps=gps, stops=stops, loaded_at=loaded_at, needs_loading=needs_loading(route), base=route.base or depot_name,
                 readings=[Reading(time=hhmm(m), temp_c=c, too_warm=c > limit) for m, c in reversed(route.readings)],
                 door_effect=door_effect(others, set_c, ambient[int(now // 60) % 24]) if others else [])


def view_plan(plan: StoredPlan, store: Store, ambient: Sequence[float], delivered: Sequence[Delivered], now: float, depot_name: str,
              gps: Optional[dict[str, Gps]] = None, loaded: Optional[dict[str, str]] = None) -> Plan:
    gps, loaded = gps or {}, loaded or {}
    done = {r.truck_id: {d.order_id: d for d in delivered if d.truck_id == r.truck_id} for r in plan.routes}
    routes = [view_route(r, store, ambient, done[r.truck_id], now, gps.get(r.truck_id), loaded.get(r.truck_id), depot_name) for r in plan.routes]
    bases = [Depot(name=depot_name, position=plan.depot)] + list({r.start_position: Depot(name=r.base, position=r.start_position)
                                                                  for r in plan.routes if r.base and r.start_position != plan.depot}.values())
    scheds = [expected_schedule(r, store, ambient, progress_of(done[r.truck_id], loaded.get(r.truck_id))) for r in plan.routes]
    priced = rates(store).priced
    day = dt.date.fromisoformat(plan.date)
    conditions = Conditions(traffic=geo.traffic_source(store), weather=geo.weather_source(plan.depot, day, store),  # type: ignore[arg-type]
                            outside_now_c=round(ambient[int(now // 60) % 24], 1), outside_high_c=round(max(ambient), 1))
    return Plan(conditions=conditions, date=f"{day:%a} {day.day} {day:%b}", depot_name=depot_name, depot=plan.depot, bases=bases, estimated_cost=round(sum(x.cost for x in scheds)) if priced else None, total_km=round(sum(r.km for r in routes)),
                late_minutes=round(sum(x.late_minutes for x in scheds)), freshness_lost_pct=lost_pct(scheds),
                checks=plan.checks, unplanned=plan.unplanned, stale=plan.stale, routes=routes)


def find_route(plan: StoredPlan, truck_id: str) -> Optional[PlanRoute]:
    return next((r for r in plan.routes if r.truck_id.lower() == truck_id.lower()), None)


DOOR_STEPS = (5, 10, 15, 20, 30, 45, 60)


def door_effect(stops: Sequence[PlanStop], set_c: float, ambient_c: float, minutes: Sequence[float] = DOOR_STEPS) -> list[DoorEffect]:
    """For each opening time: the most freshness any product in `stops` loses (in %) if the doors stay open that long."""
    out = []
    for m in minutes:
        worst, which = 0.0, ""
        for s in stops:
            for it in s.items:
                x = quality.door_exposure(it.half_life_hours, quality.storage_temp(it.storage_min_c, it.storage_max_c), set_c, ambient_c, m)
                lost = (1.0 - math.exp(-x)) * 100.0
                if lost > worst:
                    worst, which = lost, f"{it.product} for {s.shop}"
        out.append(DoorEffect(minutes=round(m), lost_pct=round(worst, 2), product=which))
    return out


def lost_pct(scheds: Sequence[Schedule], extra_loss: float = 0.0, extra_value: float = 0.0) -> float:
    """Share of the goods' value lost to lower freshness, in % (the same with or without prices: a share of value)."""
    value = sum(x.value_rs for x in scheds) + extra_value
    return round(100.0 * (sum(x.loss_rs for x in scheds) + extra_loss) / value, 1) if value else 0.0
