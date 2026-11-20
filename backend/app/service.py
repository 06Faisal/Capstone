"""What each endpoint does. Keeps the stored plan in step with orders and trucks, and records what happens during the day."""
import datetime as dt
import functools
import threading
import uuid
from typing import Optional

from . import catalogue, config, geo, live, planner, replan
from .live import Delivered
from .models import (Choice, DeliveredLine, StopMove, Gps, GpsFix, Model, DaySummary, DeliveryRecord, DoorEvent, LoadingRecord, NewOrder, NewTruck, Order, Plan, Problem, ProblemKind, Product, Route,
                     HistoryDay, HistoryDelivery, HistoryProblem, OrderView, Signature, SummaryEvent, TemperatureResult, Truck, TruckLine)
from .planner import PlanRoute, StoredPlan, hhmm
from .store import Store

DAY_COLLECTIONS = ("plan", "problems", "options", "deliveries", "loading", "events", "signatures", "positions")


class TruckGps(Model):
    truck_id: str
    fix: Gps


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def _one_at_a_time(cls):
    """Requests arrive on several threads; each public method runs alone so the plan is never rebuilt or changed twice at once."""
    lock = threading.RLock()
    for name, fn in list(vars(cls).items()):
        if callable(fn) and not name.startswith("_"):
            def wrap(f):
                @functools.wraps(f)
                def run(*a, **k):
                    with lock:
                        return f(*a, **k)
                return run
            setattr(cls, name, wrap(fn))
    return cls


@_one_at_a_time
class Service:
    def __init__(self, store: Store):
        self.store = store

    # ---------------- Products
    def products(self) -> list[Product]:
        added = {p.name.lower(): p for p in self.store.all("products", Product)}
        merged = [added.pop(p.name.lower(), p) for p in catalogue.default_products()]
        return merged + list(added.values())

    def add_product(self, p: Product) -> Product:
        if not self.store.get("products", p.name.lower(), Product) and self.store.count("products") >= config.MAX_PRODUCTS:
            raise Conflict(f"The product list is full ({config.MAX_PRODUCTS} products).")
        self.store.put("products", p.name.lower(), p)
        return p

    # ---------------- Orders and trucks
    def orders(self) -> list[Order]:
        return self.store.all("orders", Order, newest_first=True)

    def add_order(self, new: NewOrder, order_id: Optional[str] = None) -> Order:
        if self.store.count("orders") >= config.MAX_ORDERS:
            raise Conflict(f"There are already {config.MAX_ORDERS} orders, the most one day can hold. Remove the ones that are finished first.")
        order = Order(**new.model_dump(), id=order_id or uuid.uuid4().hex[:8], position=geo.locate(new.drop, self.store))
        self.store.put("orders", order.id, order)
        return order

    def orders_view(self) -> list[OrderView]:
        """Orders with what has happened to them today, for the Orders screen."""
        plan = self.store.get("plan", "today", StoredPlan)
        done = {(d.truck_id, d.order_id): d.time for d in self.delivered()}
        parts: dict[str, list[tuple[str, Optional[str]]]] = {}
        for r in (plan.routes if plan else []):
            for s in r.stops:
                parts.setdefault(s.order_id, []).append((r.truck_id, done.get((r.truck_id, s.order_id))))
        out = []
        for o in self.orders():
            p = parts.get(o.id, [])
            finished = bool(p) and all(t for _, t in p)
            out.append(OrderView(**o.model_dump(), delivered_at=max(t for _, t in p) if finished else None, truck_ids=sorted({tr for tr, _ in p})))  # type: ignore[type-var]
        return out

    def _delivered_order_ids(self, plan: Optional[StoredPlan]) -> set[str]:
        if not plan:
            return set()
        done = {(d.truck_id, d.order_id) for d in self.delivered()}
        parts: dict[str, list[bool]] = {}
        for r in plan.routes:
            for s in r.stops:
                parts.setdefault(s.order_id, []).append((r.truck_id, s.order_id) in done)
        return {o for o, flags in parts.items() if flags and all(flags)}

    def update_order(self, order_id: str, new: NewOrder) -> Order:
        old = self.store.get("orders", order_id, Order)
        if not old:
            raise NotFound(f"No order {order_id}")
        if order_id in self._delivered_order_ids(self.store.get("plan", "today", StoredPlan)):
            raise Conflict("This order has already been delivered, so it cannot be changed. It is kept in the history.")
        position = old.position if new.drop.strip().lower() == old.drop.strip().lower() and old.position else geo.locate(new.drop, self.store)
        order = Order(**new.model_dump(), id=order_id, position=position)
        self.store.put("orders", order_id, order)
        return order

    def remove_order(self, order_id: str) -> None:
        if order_id in self._delivered_order_ids(self.store.get("plan", "today", StoredPlan)):
            raise Conflict("This order has already been delivered. It moves to the history at the end of the day.")
        if not self.store.delete("orders", order_id):
            raise NotFound(f"No order {order_id}")

    def trucks(self) -> list[Truck]:
        return self.store.all("trucks", Truck)

    def add_truck(self, new: NewTruck) -> Truck:
        if any(t.id.lower() == new.id.lower() for t in self.trucks()):
            raise Conflict(f"Truck {new.id} already exists")
        if self.store.count("trucks") >= config.MAX_TRUCKS:
            raise Conflict(f"There are already {config.MAX_TRUCKS} trucks, the most the app plans for.")
        role = "Spare: stays at the depot for emergencies" if new.spare else "Regular route truck"
        truck = Truck(**new.model_dump(), role=role)
        self.store.put("trucks", truck.id, truck)
        return truck

    def remove_truck(self, truck_id: str) -> None:
        if not self.store.delete("trucks", truck_id):
            raise NotFound(f"No truck {truck_id}")

    def set_available(self, truck_id: str, available: bool) -> None:
        truck = self.store.get("trucks", truck_id, Truck)
        if not truck:
            raise NotFound(f"No truck {truck_id}")
        truck.available_today = available
        self.store.put("trucks", truck.id, truck)

    # ---------------- The plan
    def _day_started(self) -> bool:
        return any(self.store.all(c, Delivered if c == "deliveries" else DoorEvent if c == "loading" else Problem) for c in ("deliveries", "loading", "problems"))

    def _is_current(self, plan: StoredPlan) -> bool:
        return plan.key == planner.plan_key(list(reversed(self.orders())), self.trucks(), live.today())

    def stored_plan(self) -> StoredPlan:
        """The day's plan. It is rebuilt by itself when orders or trucks change before anything has happened today,
        and on a new day. Once trucks are out, changes only mark it out of date (see `rebuild`)."""
        plan = self.store.get("plan", "today", StoredPlan)
        if plan is None or plan.date != live.today().isoformat() or (not self._is_current(plan) and not self._day_started()):
            plan = self.rebuild()
        return plan

    def rebuild(self) -> StoredPlan:
        """Plans the day again from the dispatch time with the current orders and trucks.
        What happened so far is saved to the history first, and orders already delivered leave the order list,
        so they are never planned again."""
        old = self.store.get("plan", "today", StoredPlan)
        if old is not None and self._day_started():
            self._archive(old, new_day=old.date != live.today().isoformat())
        # Planned before clearing: if planning fails, what was recorded today is still there.
        plan = planner.build(list(reversed(self.orders())), self.trucks(), live.today(), self.store, self.products())
        self.store.clear(DAY_COLLECTIONS)
        self.store.put("plan", "today", plan)
        return plan

    # ---------------- Changing the plan by hand
    def move_stop(self, move: StopMove) -> Plan:
        """Moves one delivery to another truck or to another place in the same truck's order, if every rule still holds:
        the right kind of truck, room on board, nothing it must be kept apart from, and no goods loaded yet on either truck.
        Arrival times, freshness and lateness follow by themselves; a late arrival is shown, not refused."""
        plan = self.stored_plan()
        src = self._route(plan, move.from_truck)
        if not 1 <= move.stop_number <= len(src.stops):
            raise NotFound(f"Truck {src.truck_id} has no stop {move.stop_number}")
        stop = src.stops[move.stop_number - 1]
        done = {(d.truck_id, d.order_id) for d in self.delivered()}
        if (src.truck_id, stop.order_id) in done:
            raise Conflict(f"{stop.shop} has already been delivered.")
        dst = next((r for r in plan.routes if r.truck_id.upper() == move.to_truck.upper()), None)
        if dst is None:  # a truck that has no deliveries yet today gets a route of its own
            truck = next((t for t in self.trucks() if t.id.upper() == move.to_truck.upper() and t.available_today), None)
            if truck is None:
                raise NotFound(f"No truck {move.to_truck} is available today")
            dst = PlanRoute(truck_id=truck.id, truck_type=truck.type, driver=truck.driver, color=config.ROUTE_COLORS[len(plan.routes) % len(config.ROUTE_COLORS)],
                            capacity=truck.capacity, loaded_minute=src.loaded_minute, start_minute=src.loaded_minute, start_position=plan.depot,
                            stops=[], end_position=plan.depot)
            plan.routes.append(dst)
        for r in {src.truck_id: src, dst.truck_id: dst}.values():
            if r.hold_position is not None or r.via is not None or r.cooling_failed_minute is not None:
                raise Conflict(f"Truck {r.truck_id} has a problem being handled. Change its stops on the Problems screen.")
        same = dst is src
        if not same:
            for r in (src, dst):
                ev = self.store.get("loading", r.truck_id, DoorEvent)
                if ev:
                    raise Conflict(f"Truck {r.truck_id} was loaded at {ev.time}, so its goods can no longer move to another truck.")
            need = catalogue.truck_type_for(min(it.storage_min_c for it in stop.items), max(it.storage_max_c for it in stop.items))
            if dst.truck_type != need:
                raise Conflict(f"{stop.shop}'s goods need a {catalogue.truck_phrase(need)}; {dst.truck_id} is a {catalogue.truck_phrase(dst.truck_type)}.")
            load = sum(planner.item_load(it) for s in dst.stops for it in s.items) + sum(planner.item_load(it) for it in stop.items)
            if load > dst.capacity + 1e-6:
                raise Conflict(f"{dst.truck_id} holds {dst.capacity:g} crates; with {stop.shop} it would carry {load:g}.")
            products = self.products()
            for other in dst.stops:
                for a in stop.items:
                    for b in other.items:
                        reasons = [r for r in catalogue.conflicts(a, b, products) if not r.startswith("they need different")]
                        if reasons and other.order_id != stop.order_id:
                            raise Conflict(f"{a.product} for {stop.shop} cannot share {dst.truck_id} with {b.product} for {other.shop}: {reasons[0]}.")
        src.stops.remove(stop)
        delivered_first = sum(1 for s in dst.stops if (dst.truck_id, s.order_id) in done)
        at = min(max(move.to_position - 1, delivered_first), len(dst.stops))  # delivered stops stay where they were
        dst.stops.insert(at, stop)
        ambient = self.ambient(plan)
        for r in {src.truck_id: src, dst.truck_id: dst}.values():
            planner.set_etas(r, planner.schedule(r, self.store, ambient))
        plan.routes = [r for r in plan.routes if r.stops]
        self.store.put("plan", "today", plan)
        what = "moved to" if not same else "moved within"
        self.add_event(hhmm(live.now_minute()), f"{stop.shop} {what} {dst.truck_id}", f"Changed by the office (stop {at + 1} of {len(dst.stops)}).")
        return self.plan()

    # ---------------- History
    def _archive(self, plan: StoredPlan, new_day: bool) -> None:
        day = dt.date.fromisoformat(plan.date)
        hid = f"{plan.date}-{uuid.uuid4().hex[:6]}"
        label = f"{day:%a} {day.day} {day:%b} {day.year}" + ("" if new_day else f", until it was planned again at {hhmm(live.now_minute())}")
        record = self._day_record(plan, hid, label, keep_signatures=True)
        self.store.put("history", hid, record)
        for oid in self._delivered_order_ids(plan):  # delivered orders are finished: they live in the history from now on
            self.store.delete("orders", oid)

    def today_record(self) -> HistoryDay:
        """Today so far, in the same form as a filed day."""
        plan = self.stored_plan()
        day = dt.date.fromisoformat(plan.date)
        return self._day_record(plan, "today", f"Today, {day:%a} {day.day} {day:%b}, so far", keep_signatures=False)

    def _day_record(self, plan: StoredPlan, hid: str, label: str, keep_signatures: bool) -> HistoryDay:
        done = {(d.truck_id, d.order_id): d for d in self.delivered()}
        rows, missing = [], []
        for r in plan.routes:
            for s in r.stops:
                d = done.get((r.truck_id, s.order_id))
                if not d:
                    missing.append(f"{s.shop} ({', '.join(it.product for it in s.items)})")
                    continue
                rec = d.record
                lines = [DeliveredLine.model_validate(x) for x in rec.get("delivered", [])]
                rows.append(HistoryDelivery(order_id=s.order_id, shop=s.shop, address=s.address, truck_id=r.truck_id, driver=r.driver, time=d.time,
                                            window=f"{hhmm(s.window_from)} to {hhmm(s.window_until)}", late=planner.minute_of(d.time) > s.window_until,
                                            lines=lines, received_by=rec.get("receivedBy", ""), damaged=bool(rec.get("damaged")), signed=bool(rec.get("signed"))))
                sig = self.store.get("signatures", f"{r.truck_id}:{s.order_id}", Signature) if keep_signatures else None
                if sig:
                    self.store.put("history-signatures", f"{hid}:{r.truck_id}:{s.order_id}", sig)
        problems = []
        for p in self.store.all("problems", Problem):
            chosen = next((o.name for o in p.options if o.id == p.chosen_option_id), None)
            problems.append(HistoryProblem(time=p.raised_at, title=p.title, outcome=f"Chose “{chosen}”" if chosen else "Noted" if not p.options else "No choice was made"))
        ambient = self.ambient(plan)
        km = sum(planner.schedule(r, self.store, ambient).km for r in plan.routes)
        cost = sum(planner.expected_cost(r, self.store, ambient) for r in plan.routes)
        return HistoryDay(id=hid, date=plan.date, label=label, delivered=sorted(rows, key=lambda x: x.time), not_delivered=missing,
                          problems=sorted(problems, key=lambda x: x.time), km=round(km, 1), cost=round(cost))

    def history(self) -> list[HistoryDay]:
        self.stored_plan()  # a new day files yesterday first
        return sorted(self.store.all("history", HistoryDay), key=lambda h: h.id, reverse=True)[:90]

    def history_signature(self, history_id: str, truck_id: str, order_id: str) -> Signature:
        sig = self.store.get("history-signatures", f"{history_id}:{truck_id}:{order_id}", Signature)
        if not sig:
            raise NotFound("No signature for this delivery")
        return sig

    def ambient(self, plan: StoredPlan) -> list[float]:
        return geo.hourly_temperature(plan.depot, live.today(), self.store)

    def delivered(self) -> list[Delivered]:
        return self.store.all("deliveries", Delivered)

    def plan(self) -> Plan:
        plan = self.stored_plan()
        gps = {g.truck_id: g.fix for g in self.store.all("positions", TruckGps)}
        loaded = {r.truck_id: ev.time for r in plan.routes if (ev := self.store.get("loading", r.truck_id, DoorEvent))}
        view = live.view_plan(plan, self.store, self.ambient(plan), self.delivered(), live.now_minute(), f"{config.DEPOT_NAME}, {config.CITY}", gps, loaded)
        view.outdated = not self._is_current(plan)
        return view

    def _route(self, plan: StoredPlan, truck_id: str):
        route = live.find_route(plan, truck_id)
        if not route:
            raise NotFound(f"Truck {truck_id} has no route today")
        return route

    def driver_route(self, truck_id: str) -> Route:
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        done = {d.order_id: d for d in self.delivered() if d.truck_id == route.truck_id}
        gps = self.store.get("positions", route.truck_id, TruckGps)
        ev = self.store.get("loading", route.truck_id, DoorEvent)
        return live.view_route(route, self.store, self.ambient(plan), done, live.now_minute(), gps.fix if gps else None, ev.time if ev else None)

    def record_position(self, truck_id: str, fix: GpsFix, at: Optional[float] = None) -> None:
        """The driver's phone reports where it is. Kept for today; the office map shows it while it is fresh."""
        route = self._route(self.stored_plan(), truck_id)
        minute = at if at is not None else live.now_minute()
        gps = Gps(time=hhmm(minute), minute=minute, position=(round(fix.lat, 6), round(fix.lng, 6)), accuracy_m=round(fix.accuracy_m), fresh=True)
        self.store.put("positions", route.truck_id, TruckGps(truck_id=route.truck_id, fix=gps))

    # ---------------- Driver records
    def door_events(self, truck_id: str) -> list[DoorEvent]:
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        events = [e for e in [self.store.get("loading", route.truck_id, DoorEvent)] if e]
        by_id = {s.order_id: s for s in route.stops}
        for d in self.delivered():
            if d.truck_id == route.truck_id and d.order_id in by_id:
                s = by_id[d.order_id]
                what = f"{s.items[0].quantity:g} {s.items[0].unit}" if len(s.items) == 1 else f"{len(s.items)} items"
                events.append(DoorEvent(place=f"{s.shop}, {s.area}", time=d.time, detail=f"{what} out", minutes=d.door_minutes))
        return events

    def record_loading(self, truck_id: str, rec: LoadingRecord, at: Optional[float] = None) -> None:
        route = self._route(self.stored_plan(), truck_id)
        done_before = self.store.get("loading", route.truck_id, DoorEvent)
        if done_before:
            raise Conflict(f"Truck {route.truck_id} was already loaded at {done_before.time}.")
        if route.via is not None:
            raise Conflict(f"Truck {route.truck_id} takes its cargo over on the road, not at the depot.")
        self.store.put("loading", route.truck_id, DoorEvent(place=f"Loading at {config.DEPOT_NAME}", time=hhmm(at if at is not None else live.now_minute()),
                                                            detail=f"{rec.stops_loaded} stops loaded", minutes=max(1, round(rec.door_seconds / 60))))

    def record_delivery(self, truck_id: str, rec: DeliveryRecord, at: Optional[float] = None) -> None:
        route = self._route(self.stored_plan(), truck_id)
        if not 1 <= rec.stop_number <= len(route.stops):
            raise NotFound(f"Truck {truck_id} has no stop {rec.stop_number}")
        stop = route.stops[rec.stop_number - 1]
        # A truck delivers only what it carries: loaded at the depot, or taken over on the road (a spare truck).
        if route.via is None and not self.store.get("loading", route.truck_id, DoorEvent):
            raise Conflict("Load the truck at the depot first: the goods are not on board yet.")
        if self.store.get("deliveries", f"{route.truck_id}:{stop.order_id}", Delivered):
            raise Conflict(f"{stop.shop} has already been delivered.")
        when = hhmm(at if at is not None else live.now_minute())
        key = f"{route.truck_id}:{stop.order_id}"
        # The signature image is kept on its own, so the screens that list deliveries every few seconds stay light.
        self.store.put("signatures", key, Signature(shop=f"{stop.shop}, {stop.area}", received_by=rec.received_by, time=when, image=rec.signature))
        record = {**rec.model_dump(by_alias=True, exclude={"signature"}), "signed": True}
        self.store.put("deliveries", key, Delivered(truck_id=route.truck_id, order_id=stop.order_id, time=when,
                                                    door_minutes=max(1, round(rec.door_seconds / 60)), record=record))
        short = [f"{l.name}: {l.delivered:g} of {l.expected:g} {l.unit}" for l in rec.delivered if l.delivered < l.expected]
        if short or rec.damaged:
            detail = "; ".join(short + (["goods reported damaged"] if rec.damaged else []))
            self.add_event(when, f"{stop.shop} received less than ordered", f"{detail}. Signed by {rec.received_by}.")

    def record_temperature(self, truck_id: str, temp_c: float, at: Optional[float] = None) -> TemperatureResult:
        """Keeps a reading of the truck's temperature. Freshness is worked out from it from now on; a reading above the
        safe limit raises a cooling problem for the dispatcher, unless one is already open for this truck."""
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        minute = at if at is not None else live.now_minute()
        route.readings = [r for r in route.readings if r[0] <= minute][-(config.MAX_READINGS - 1):] + [(minute, temp_c)]
        self.store.put("plan", "today", plan)
        limit = config.SAFE_MAX_TEMP[route.truck_type]
        if temp_c <= limit:
            return TemperatureResult(too_warm=False)
        if route.cooling_failed_minute is not None:
            return TemperatureResult(too_warm=True)
        note = f"Truck reads {temp_c:g} °C; it should stay at or below {limit:g} °C."
        return TemperatureResult(too_warm=True, problem=self.report_problem(route.truck_id, "cooling", note, at=minute))

    def signature(self, truck_id: str, order_id: str) -> Signature:
        sig = self.store.get("signatures", f"{truck_id}:{order_id}", Signature)
        if not sig:
            raise NotFound("No signature for this delivery")
        return sig

    # ---------------- Problems
    def problems(self) -> list[Problem]:
        self.stored_plan()
        return self.store.all("problems", Problem, newest_first=True)

    def report_problem(self, truck_id: str, kind: ProblemKind, note: str = "", at: Optional[float] = None) -> Problem:
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        minute = at if at is not None else live.now_minute()
        ambient = self.ambient(plan)
        done_ids = {d.order_id for d in self.delivered() if d.truck_id == route.truck_id}
        sched = planner.schedule(route, self.store, ambient, minute)
        _, position, _ = live.geometry(sched, minute, self.store)
        if not [s for s in route.stops if s.order_id not in done_ids] and kind in ("cooling", "traffic", "cannot-deliver"):
            raise Conflict("Every delivery on this truck is already made, so there is nothing on board to report about.")
        sit = replan.Situation(route, [s for s in route.stops if s.order_id in done_ids], [s for s in route.stops if s.order_id not in done_ids], position, minute)
        title, summary = replan.title(kind, route.truck_id, position, len(sit.left))
        if note:
            summary += f" Driver's note: {note}"
        spares = replan.free_spares(plan, self.trucks(), route.truck_type)
        color = config.ROUTE_COLORS[len(plan.routes) % len(config.ROUTE_COLORS)]
        if sit.left:
            options, stored = replan.evaluate(plan, sit, replan.candidates(kind, sit, spares, plan.depot, color, self.store, ambient), self.store, ambient)
        else:  # everything is delivered: nothing to re-plan, the report is only recorded for the office
            options, stored = [], []
            summary += " All deliveries were already made, so there is nothing to re-plan."
        problem = Problem(id=uuid.uuid4().hex[:8], truck_id=route.truck_id, kind=kind, title=title, summary=summary, raised_at=hhmm(minute), options=options)
        if kind == "breakdown" and not spares and sit.left:
            problem.summary += " No spare truck of this type is free."
        self.store.put("problems", problem.id, problem)
        for o, s in zip(options, stored):
            self.store.put("options", f"{problem.id}:{o.id}", s)
        if not options:  # nothing to decide; it goes straight into the day's record
            self.add_event(problem.raised_at, title, summary)
        if sit.left:
            self._mark_on_route(plan, route, kind, sit)
        return problem

    def _mark_on_route(self, plan: StoredPlan, route, kind: ProblemKind, sit) -> None:
        """Until someone decides, the plan shows what is happening: a broken truck stands still, a warm truck keeps driving."""
        if kind == "breakdown":
            route.stops = sit.done + sit.left
            route.hold_position, route.hold_from, route.hold_until, route.hold_after = sit.position, sit.minute, None, len(sit.done)
        elif kind == "cooling":
            route.cooling_failed_minute = sit.minute
        elif kind == "traffic":
            route.slowdown_from, route.slowdown = sit.minute, config.TRAFFIC_SLOWDOWN
        else:
            return
        self.store.put("plan", "today", plan)

    def choose(self, problem_id: str, choice: Choice) -> Problem:
        plan = self.stored_plan()
        problem = self.store.get("problems", problem_id, Problem)
        if not problem:
            raise NotFound(f"No problem {problem_id}")
        if problem.chosen_option_id:
            raise Conflict("A choice was already made for this problem")
        option = next((o for o in problem.options if o.id == choice.option_id), None)
        routes = self.store.get("options", f"{problem_id}:{choice.option_id}", replan.OptionRoutes)
        if not option or not routes:
            raise NotFound(f"No option {choice.option_id}")
        i = next(i for i, r in enumerate(plan.routes) if r.truck_id == routes.replace)
        ambient = self.ambient(plan)
        for r in routes.routes:
            planner.set_etas(r, planner.schedule(r, self.store, ambient))
        plan.routes[i:i + 1] = routes.routes
        self.store.put("plan", "today", plan)
        problem.chosen_option_id = option.id
        self.store.put("problems", problem.id, problem)
        worst = replan.worst_cost(problem.options)
        saved = f" This saved about ₹{round(worst - option.estimated_cost):,} compared with the costliest choice." if worst and worst > option.estimated_cost else ""
        self.add_event(problem.raised_at, problem.title, f"You chose “{option.name}”.{saved}")
        return problem

    # ---------------- The day
    def add_event(self, time: str, title: str, detail: str) -> None:
        self.store.put("events", uuid.uuid4().hex[:8], SummaryEvent(time=time, title=title, detail=detail))

    def summary(self) -> DaySummary:
        plan = self.stored_plan()
        ambient, now = self.ambient(plan), live.now_minute()
        delivered = {(d.truck_id, d.order_id): d for d in self.delivered()}
        total = done = on_time = fresh = 0
        lines = []
        for r in plan.routes:
            sched = planner.schedule(r, self.store, ambient, now)
            status = live.status_of(r, sched, {o for t, o in delivered if t == r.truck_id}, now)
            n_done = 0
            for s, qs in zip(r.stops, sched.qualities):
                total += 1
                d = delivered.get((r.truck_id, s.order_id))
                if d:
                    n_done += 1
                    on_time += planner.minute_of(d.time) <= s.window_until
                    fresh += min(qs) >= config.OK_QUALITY
            done += n_done
            extra = {"Broken down": " · broke down", "Cooling failed": " · cooling failed"}.get(status, "")
            lines.append(TruckLine(id=r.truck_id, text=f"{n_done} of {len(r.stops)} delivered · {sched.km:.0f} km{extra}"))
        cost = round(sum(planner.expected_cost(r, self.store, ambient) for r in plan.routes))
        diff = cost - plan.planned_cost
        note = "Same as planned" if abs(diff) < 1 else f"₹{abs(round(diff)):,} {'more' if diff > 0 else 'less'} than planned"
        events = sorted(self.store.all("events", SummaryEvent), key=lambda e: e.time)
        return DaySummary(delivered=f"{done} of {total}", on_time=f"{on_time} of {done}", fresh=f"{fresh} of {done}", cost=cost, cost_note=note, events=events, trucks=lines)

    # ---------------- Form helpers
    def check(self, items):
        return catalogue.check(items, self.products())
