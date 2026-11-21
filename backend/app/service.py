"""What each endpoint does. Keeps the stored plan in step with orders and trucks, and records what happens during the day."""
import datetime as dt
import functools
import logging
import threading
import uuid
from typing import Optional

from pydantic import ValidationError

from . import catalogue, config, geo, live, planner, replan
from .live import Delivered
from .models import (BulkResult, Choice, DeliveredLine, StopMove, Gps, GpsFix, Model, DaySummary, DeliveryRecord, DoorEvent, LoadingRecord, NewOrder, NewTruck, Order, Plan, Problem, ProblemKind, Product, Route,
                     HistoryDay, HistoryDelivery, HistoryProblem, MissedDelivery, Reading, TruckLog, OrderView, Signature, SummaryEvent, TemperatureResult, Truck, TruckLine)
from .planner import PlanRoute, StoredPlan, hhmm
from .store import Store

log = logging.getLogger("coldchain.service")
DEPOT_LABEL = lambda: f"{config.DEPOT_NAME}, {config.CITY}"  # noqa: E731  # the main depot as the screens name it
DAY_COLLECTIONS = ("plan", "problems", "options", "deliveries", "loading", "events", "signatures", "positions")


class TruckGps(Model):
    truck_id: str
    fix: Gps


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def phone_time(at: Optional[str]) -> Optional[float]:
    """The time the phone says something happened, for a record sent later because there was no signal.
    Only within the last 12 hours and not in the future; otherwise (or without one) the server's time is used."""
    if not at:
        return None
    minute, now = planner.minute_of(at), live.now_minute()
    return minute if 0 <= now - minute <= 12 * 60 else None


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
        order = Order(**new.model_dump(), id=order_id or uuid.uuid4().hex[:8], position=geo.locate(new.drop, self.store), **self._pickup(new.pickup))
        self.store.put("orders", order.id, order)
        return order

    def _pickup(self, pickup: str, old: Optional[Order] = None) -> dict:
        """Where the goods are: None at the main depot; another depot's place when they are at a truck's own depot;
        otherwise the address found on the map. Trucks based where the goods are load them; others collect them (planner)."""
        text = pickup.strip().lower()
        if text in {config.DEPOT_NAME.lower(), config.DEPOT_PLACE.lower(), f"{config.DEPOT_NAME}, {config.CITY}".lower()}:
            return {"pickup_position": None, "pickup_found": True}
        depot = next((t for t in self.trucks() if t.base and t.base_position and t.base.strip().lower() == text), None)
        if depot:
            return {"pickup_position": depot.base_position, "pickup_found": True}
        if old and old.pickup.strip().lower() == text and old.pickup_position:
            return {"pickup_position": old.pickup_position, "pickup_found": True}
        position = geo.locate(pickup, self.store)
        return {"pickup_position": position, "pickup_found": position is not None}

    def add_orders(self, orders: list[NewOrder]) -> BulkResult:
        """Orders from an uploaded list. Each is added on its own: one that cannot be added is reported, the rest still are."""
        added, problems = 0, []
        for o in orders:
            try:
                self.add_order(o)
                added += 1
            except Conflict as e:
                problems.append(f"{o.shop}: {e}")
        return BulkResult(added=added, problems=problems)

    def orders_view(self) -> list[OrderView]:
        """Orders with what has happened to them today, for the Orders screen."""
        plan = self.store.get("plan", "today", StoredPlan)
        done = {(d.truck_id, d.order_id): d.time for d in self.delivered()}
        parts: dict[str, list[tuple[str, Optional[str]]]] = {}
        for r in (plan.routes if plan else []):
            for s in r.stops:
                if s.kind == "drop":
                    parts.setdefault(s.order_id, []).append((r.truck_id, done.get((r.truck_id, s.key))))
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
                if s.kind == "drop":
                    parts.setdefault(s.order_id, []).append((r.truck_id, s.key) in done)
        return {o for o, flags in parts.items() if flags and all(flags)}

    def update_order(self, order_id: str, new: NewOrder) -> Order:
        old = self.store.get("orders", order_id, Order)
        if not old:
            raise NotFound(f"No order {order_id}")
        if order_id in self._delivered_order_ids(self.store.get("plan", "today", StoredPlan)):
            raise Conflict("This order has already been delivered, so it cannot be changed. It is kept in the history.")
        position = old.position if new.drop.strip().lower() == old.drop.strip().lower() and old.position else geo.locate(new.drop, self.store)
        order = Order(**new.model_dump(), id=order_id, position=position, **self._pickup(new.pickup, old))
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
        base_position = geo.locate(new.base, self.store) if new.base else None
        if new.base and base_position is None:
            raise Conflict(f"Could not find the depot “{new.base}” on the map. Add the area or town to the address.")
        role = "Spare: stays at its depot for emergencies" if new.spare else "Regular route truck"
        truck = Truck(**new.model_dump(), role=role, base_position=base_position)
        self.store.put("trucks", truck.id, truck)
        return truck

    def update_truck(self, truck_id: str, new: NewTruck) -> Truck:
        """Changes a truck (its name stays). Once it is out with goods on board, only the driver's name may change."""
        old = self.store.get("trucks", truck_id, Truck)
        if not old:
            raise NotFound(f"No truck {truck_id}")
        if new.id != old.id:
            raise Conflict("A truck's name cannot change. Add it as a new truck instead.")
        if self._on_the_road(old.id) and new.model_dump(exclude={"driver"}) != NewTruck(**old.model_dump()).model_dump(exclude={"driver"}):
            raise Conflict(f"Truck {old.id} is on the road with goods on board; only its driver's name can change today.")
        base_position = old.base_position if new.base == old.base else (geo.locate(new.base, self.store) if new.base else None)
        if new.base and base_position is None:
            raise Conflict(f"Could not find the depot “{new.base}” on the map. Add the area or town to the address.")
        role = "Spare: stays at its depot for emergencies" if new.spare else "Regular route truck"
        truck = Truck(**new.model_dump(), role=role, base_position=base_position, available_today=old.available_today)
        self.store.put("trucks", truck.id, truck)
        return truck

    def remove_truck(self, truck_id: str) -> None:
        if self._on_the_road(truck_id):
            raise Conflict(f"Truck {truck_id} is on the road with goods on board. Let it finish, or move its deliveries on the Problems or Plan screen first.")
        if not self.store.delete("trucks", truck_id):
            raise NotFound(f"No truck {truck_id}")

    def set_available(self, truck_id: str, available: bool) -> None:
        truck = self.store.get("trucks", truck_id, Truck)
        if not truck:
            raise NotFound(f"No truck {truck_id}")
        if not available and self._on_the_road(truck_id):
            raise Conflict(f"Truck {truck_id} is on the road with goods on board, so it cannot be switched off today.")
        truck.available_today = available
        self.store.put("trucks", truck.id, truck)

    def _on_the_road(self, truck_id: str) -> bool:
        """The truck has goods on board today: loaded at the depot (or taken over on the road) and not all delivered."""
        plan, _ = self._load_plan()
        route = live.find_route(plan, truck_id) if plan and plan.date == live.today().isoformat() else None
        if route is None:
            return False
        done = {d.order_id for d in self.delivered() if d.truck_id == route.truck_id}
        return self._has_goods(route, done) and any(s.key not in done for s in route.stops)

    def _has_goods(self, route: PlanRoute, done: set[str] | dict) -> bool:
        """The truck has taken goods on today: loaded at its depot, taken cargo over (a spare truck), or collected or dropped some."""
        return route.via is not None or bool(done) or self.store.get("loading", route.truck_id, DoorEvent) is not None

    # ---------------- The plan
    def _plan_key(self) -> str:
        return planner.plan_key(list(reversed(self.orders())), self.trucks(), live.today(), self.store.all("products", Product))

    def _day_started(self) -> bool:
        return any(self.store.all(c, Delivered if c == "deliveries" else DoorEvent if c == "loading" else Problem) for c in ("deliveries", "loading", "problems"))

    def _is_current(self, plan: StoredPlan) -> bool:
        return plan.key == self._plan_key()

    def _load_plan(self) -> tuple[Optional[StoredPlan], Optional[str]]:
        """The stored plan and its record exactly as saved. A plan that cannot be read counts as missing (and is planned again)."""
        raw = self.store.get_raw("plan", "today")
        if raw is None:
            return None, None
        try:
            plan = StoredPlan.model_validate_json(raw)
        except ValidationError:
            log.warning("The stored plan could not be read; planning the day again")
            return None, raw
        plan._saved = raw
        return plan, raw

    def _save_plan(self, plan: StoredPlan) -> None:
        """Saves a changed plan, unless another request changed it after it was read (several copies of the server run at once).
        Then nothing is saved, so neither change is lost without anyone knowing."""
        if not self.store.replace_if("plan", "today", plan, plan._saved):
            raise Conflict("The plan was changed from another screen at the same moment. Nothing was saved; please try again.")
        plan._saved = plan.model_dump_json(by_alias=True)

    def stored_plan(self) -> StoredPlan:
        """The day's plan. It is made by itself on a new day, and again when orders or trucks change before anything has
        happened today. Once trucks are out, changes only mark it out of date (see `rebuild`)."""
        plan, raw = self._load_plan()
        if plan is None or plan.date != live.today().isoformat() or (not self._is_current(plan) and not self._day_started()):
            plan = self._replan(plan, raw)
        return plan

    def rebuild(self) -> StoredPlan:
        """The office plans the day again with the current orders and trucks (see `_replan`)."""
        plan, raw = self._load_plan()
        if plan is not None and plan.date == live.today().isoformat():
            waiting = next((p for p in self.store.all("problems", Problem) if p.options and not p.chosen_option_id), None)
            if waiting:
                raise Conflict(f"First choose what happens about “{waiting.title}” on the Problems screen; a new plan cannot know your choice.")
        return self._replan(plan, raw)

    def _replan(self, old: Optional[StoredPlan], raw: Optional[str]) -> StoredPlan:
        """Plans the day (again). What already happened stays true:
        - goods already delivered leave the order list (a whole order, or the parts of it delivered), and the day so far is filed in the history;
        - a truck that is out with goods on board keeps them and carries on from where it is now;
        - everything else is planned on the other trucks, leaving the depot now, or at the dispatch time if that is later.
        The new plan is worked out before anything is changed, and saved only if no other copy of the server planned at the same moment."""
        today, now = live.today(), live.now_minute()
        started = old is not None and self._day_started()
        delivered = self.delivered() if started else []
        gone = self._delivered_items(old, delivered) if started and old is not None else {}
        orders, finished, changed = [], [], []
        for o in reversed(self.orders()):
            items = [it for it in o.items if it.product.lower() not in gone.get(o.id, set())]
            if not items:
                finished.append(o.id)
                continue
            if len(items) < len(o.items):
                o = o.model_copy(update={"items": items})
                changed.append(o)
            orders.append(o)
        carried = self._carried_on(old, delivered, now) if started and old is not None and old.date == today.isoformat() else []
        on_board = {(s.order_id, it.product.lower()) for r in carried for s in r.stops if s.kind == "drop" for it in s.items}
        to_plan = []
        for o in orders:
            items = [it for it in o.items if (o.id, it.product.lower()) not in on_board]
            if items:
                to_plan.append(o if len(items) == len(o.items) else o.model_copy(update={"items": items}))
        trucks = self.trucks()
        busy = {r.truck_id for r in carried}
        plan = planner.build(to_plan, [t for t in trucks if t.id not in busy], today, self.store, self.products(), earliest=now)
        free = [c for c in config.ROUTE_COLORS if c not in {r.color for r in carried}] or config.ROUTE_COLORS
        for i, r in enumerate(plan.routes):
            r.color = free[i % len(free)]
        plan.routes = carried + plan.routes
        ambient = geo.hourly_temperature(plan.depot, today, self.store)
        plan.planned_cost = round(sum(planner.expected_cost(r, self.store, ambient) for r in plan.routes))
        plan.key = planner.plan_key(orders, trucks, today, self.store.all("products", Product))

        if not self.store.replace_if("plan", "today", plan, raw):
            again, _ = self._load_plan()  # another copy of the server planned at the same moment: its plan stands
            if again is None:
                raise Conflict("The plan was being made from another screen at the same moment. Please try again.")
            return again
        plan._saved = plan.model_dump_json(by_alias=True)
        kept = {r.truck_id: (self.store.get("loading", r.truck_id, DoorEvent), self.store.get("positions", r.truck_id, TruckGps)) for r in carried}
        if started and old is not None:
            self._archive(old, new_day=old.date != today.isoformat())
            for oid in finished:
                self.store.delete("orders", oid)
            for o in changed:
                self.store.put("orders", o.id, o)
        self.store.clear(c for c in DAY_COLLECTIONS if c != "plan")
        for truck_id, (loading, gps) in kept.items():  # the trucks still out keep their loading record and phone position
            if loading:
                self.store.put("loading", truck_id, loading)
            if gps:
                self.store.put("positions", truck_id, gps)
        return plan

    def _delivered_items(self, plan: StoredPlan, delivered: list[Delivered]) -> dict[str, set[str]]:
        """For each order, the products (lower case) already delivered today."""
        stops = {(r.truck_id, s.key): s for r in plan.routes for s in r.stops if s.kind == "drop"}
        out: dict[str, set[str]] = {}
        for d in delivered:
            stop = stops.get((d.truck_id, d.order_id))
            if stop:
                out.setdefault(d.order_id, set()).update(it.product.lower() for it in stop.items)
        return out

    def _carried_on(self, plan: StoredPlan, delivered: list[Delivered], now: float) -> list[PlanRoute]:
        """The trucks that are out with goods on board. Their goods cannot move to another truck by planning again,
        so each keeps its remaining stops and carries on from where it is now (its phone's position when fresh)."""
        ambient, out = self.ambient(plan), []
        for r in plan.routes:
            done = {d.order_id: d for d in delivered if d.truck_id == r.truck_id}
            left = [s.model_copy(deep=True) for s in r.stops if s.key not in done]
            loading = self.store.get("loading", r.truck_id, DoorEvent)
            if not left or not self._has_goods(r, done):
                continue
            if r.via is not None and not done:  # a spare truck still on its way to take the cargo over
                out.append(r.model_copy(deep=True, update={"stops": left}))
                continue
            sched = planner.schedule(r, self.store, ambient, now, live.progress_of(done, loading.time if loading else None))
            _, position, _ = live.geometry(sched, now, self.store)
            gps = self.store.get("positions", r.truck_id, TruckGps)
            if gps and 0 <= now - gps.fix.minute <= config.GPS_FRESH_MINUTES:
                position = gps.fix.position
            held = r.hold_position is not None and (r.hold_until is None or r.hold_until > now)
            before = sum(1 for s in r.stops[: r.hold_after] if s.key not in done)
            out.append(r.model_copy(deep=True, update={
                "stops": left, "start_position": position, "start_minute": now, "via": None, "hold_after": before if held else 0,
                "hold_position": r.hold_position if held else None, "hold_from": now if held else None, "hold_until": r.hold_until if held else None}))
        return out

    def _progress(self, route: PlanRoute, delivered: list[Delivered]) -> planner.Progress:
        """What really happened on this truck today, so times follow the truck and not only the plan."""
        loading = self.store.get("loading", route.truck_id, DoorEvent)
        return live.progress_of({d.order_id: d for d in delivered if d.truck_id == route.truck_id}, loading.time if loading else None)

    # ---------------- Changing the plan by hand
    def move_stop(self, move: StopMove) -> Plan:
        """Moves one delivery to another truck or to another place in the same truck's order, if every rule still holds:
        the right kind of truck, room on board, nothing it must be kept apart from, and no goods loaded yet on either truck.
        Arrival times, freshness and lateness follow by themselves; a late arrival is shown, not refused."""
        plan = self.stored_plan()
        src = self._route(plan, move.from_truck)
        stop = next((s for s in src.stops if s.key == move.stop_id), None)
        if stop is None:
            raise NotFound(f"That delivery is no longer on truck {src.truck_id}. The plan has been refreshed.")
        done = {(d.truck_id, d.order_id) for d in self.delivered()}
        if (src.truck_id, stop.key) in done:
            raise Conflict(f"{stop.shop} has already been {'collected' if stop.kind == 'collect' else 'delivered'}.")
        collected = stop.order_id in planner.collected_here(src)
        if collected and move.to_truck.upper() != src.truck_id.upper():
            raise Conflict(f"{stop.shop}'s goods are collected and delivered by the same truck. To use another truck, change the order and plan again.")
        dst = next((r for r in plan.routes if r.truck_id.upper() == move.to_truck.upper()), None)
        if dst is None:  # a truck that has no deliveries yet today gets a route of its own
            truck = next((t for t in self.trucks() if t.id.upper() == move.to_truck.upper() and t.available_today), None)
            if truck is None:
                raise NotFound(f"No truck {move.to_truck} is available today")
            home = truck.base_position or plan.depot
            dst = PlanRoute(truck_id=truck.id, truck_type=truck.type, driver=truck.driver, color=config.ROUTE_COLORS[len(plan.routes) % len(config.ROUTE_COLORS)],
                            capacity=truck.capacity, loaded_minute=src.loaded_minute, start_minute=src.loaded_minute, start_position=home,
                            stops=[], end_position=home, base=truck.base if truck.base_position else "")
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
            need = catalogue.truck_type_for(max(it.storage_min_c for it in stop.items), min(it.storage_max_c for it in stop.items))  # what all its goods accept
            if dst.truck_type != need:
                raise Conflict(f"{stop.shop}'s goods need a {catalogue.truck_phrase(need)}; {dst.truck_id} is a {catalogue.truck_phrase(dst.truck_type)}.")
            if any(s.order_id == stop.order_id for s in dst.stops):
                raise Conflict(f"{dst.truck_id} already carries the other part of {stop.shop}'s delivery. The parts were split because they must travel apart.")
            load = sum(planner.item_load(it) for s in dst.stops for it in s.items) + sum(planner.item_load(it) for it in stop.items)
            if load > dst.capacity + 1e-6:
                raise Conflict(f"{dst.truck_id} holds {dst.capacity:g} crates; with {stop.shop} it would carry {load:g}.")
            products = self.products()
            for other in dst.stops:  # the same rules as the planner, so a move can never make a plan the planner would refuse
                for a in stop.items:
                    for b in other.items:
                        reasons = catalogue.conflicts(a, b, products)
                        if reasons:
                            raise Conflict(f"{a.product} for {stop.shop} cannot share {dst.truck_id} with {b.product} for {other.shop}: {reasons[0]}.")
        src.stops.remove(stop)
        delivered_first = sum(1 for s in dst.stops if (dst.truck_id, s.key) in done)
        at = min(max(move.to_position - 1, delivered_first), len(dst.stops))  # delivered stops stay where they were
        dst.stops.insert(at, stop)
        if collected:  # goods are dropped only after they were collected
            keys = [s.key for s in dst.stops]
            if keys.index(f"{stop.order_id}-collect") > keys.index(stop.order_id):
                raise Conflict(f"{stop.shop}'s goods must be collected before they are delivered.")
        ambient = self.ambient(plan)
        for r in {src.truck_id: src, dst.truck_id: dst}.values():
            planner.set_etas(r, planner.schedule(r, self.store, ambient))
        plan.routes = [r for r in plan.routes if r.stops]
        self._save_plan(plan)
        what = "moved to" if not same else "moved within"
        self.add_event(hhmm(live.now_minute()), f"{stop.shop} {what} {dst.truck_id}", f"Changed by the office (stop {at + 1} of {len(dst.stops)}).")
        return self.plan()

    # ---------------- History
    def _archive(self, plan: StoredPlan, new_day: bool) -> None:
        """Files the day so far (or the finished day) in the history, with its signatures."""
        day = dt.date.fromisoformat(plan.date)
        hid = f"{plan.date}-{uuid.uuid4().hex[:6]}"
        label = f"{day:%a} {day.day} {day:%b} {day.year}" + ("" if new_day else f", until it was planned again at {hhmm(live.now_minute())}")
        self.store.put("history", hid, self._day_record(plan, hid, label, keep_signatures=True))
        if config.HISTORY_KEEP_DAYS > 0:  # days older than the keeping time go, with their signatures
            cutoff = (live.today() - dt.timedelta(days=config.HISTORY_KEEP_DAYS)).isoformat()
            self.store.delete_before("history", cutoff)
            self.store.delete_before("history-signatures", cutoff)

    def today_record(self) -> HistoryDay:
        """Today so far, in the same form as a filed day."""
        plan = self.stored_plan()
        day = dt.date.fromisoformat(plan.date)
        return self._day_record(plan, "today", f"Today, {day:%a} {day.day} {day:%b}, so far", keep_signatures=False)

    def _day_record(self, plan: StoredPlan, hid: str, label: str, keep_signatures: bool) -> HistoryDay:
        delivered = self.delivered()
        done = {(d.truck_id, d.order_id): d for d in delivered}
        rows, missing, missed = [], [], []
        for r in plan.routes:
            for s in r.stops:
                if s.kind != "drop":  # collections are part of their delivery
                    continue
                d = done.get((r.truck_id, s.key))
                if not d:
                    missing.append(f"{s.shop} ({', '.join(it.product for it in s.items)})")
                    missed.append(MissedDelivery(order_id=s.order_id, shop=s.shop, address=s.address, truck_id=r.truck_id, driver=r.driver,
                                                 window=f"{hhmm(s.window_from)} to {hhmm(s.window_until)}", products=[it.product for it in s.items]))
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
        ambient, now = self.ambient(plan), live.now_minute()
        km = sum(planner.schedule(r, self.store, ambient, now, self._progress(r, delivered)).km for r in plan.routes)
        cost = sum(planner.expected_cost(r, self.store, ambient, self._progress(r, delivered)) for r in plan.routes)
        logs = []
        for r in plan.routes:
            limit = planner.alarm_limit(r.truck_type, [it for s in r.stops if s.kind == "drop" for it in s.items])
            logs.append(TruckLog(truck_id=r.truck_id, driver=r.driver, set_temp=planner.route_set_point(r), max_temp=limit,
                                 readings=[Reading(time=hhmm(m), temp_c=c, too_warm=c > limit) for m, c in r.readings]))
        return HistoryDay(id=hid, date=plan.date, label=label, delivered=sorted(rows, key=lambda x: x.time), not_delivered=missing, missed=missed, temperatures=logs,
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
        view = live.view_plan(plan, self.store, self.ambient(plan), self.delivered(), live.now_minute(), DEPOT_LABEL(), gps, loaded)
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
        return live.view_route(route, self.store, self.ambient(plan), done, live.now_minute(), gps.fix if gps else None, ev.time if ev else None, DEPOT_LABEL())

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
        by_key = {s.key: s for s in route.stops}
        for d in self.delivered():
            if d.truck_id == route.truck_id and d.order_id in by_key:
                s = by_key[d.order_id]
                what = f"{s.items[0].quantity:g} {s.items[0].unit}" if len(s.items) == 1 else f"{len(s.items)} items"
                events.append(DoorEvent(place=f"{s.shop}, {s.area}", time=d.time, detail=f"{what} {'in' if s.kind == 'collect' else 'out'}", minutes=d.door_minutes))
        return events

    def record_loading(self, truck_id: str, rec: LoadingRecord, at: Optional[float] = None) -> None:
        route = self._route(self.stored_plan(), truck_id)
        done_before = self.store.get("loading", route.truck_id, DoorEvent)
        if done_before:
            raise Conflict(f"Truck {route.truck_id} was already loaded at {done_before.time}.")
        if route.via is not None:
            raise Conflict(f"Truck {route.truck_id} takes its cargo over on the road, not at the depot.")
        if not planner.needs_loading(route):
            raise Conflict(f"Truck {route.truck_id} collects all its goods on the way; there is nothing to load at the depot.")
        self.store.put("loading", route.truck_id, DoorEvent(place=f"Loading at {route.base or config.DEPOT_NAME}", time=hhmm(at if at is not None else live.now_minute()),
                                                            detail=f"{rec.stops_loaded} stops loaded", minutes=max(1, round(rec.door_seconds / 60))))

    def record_delivery(self, truck_id: str, rec: DeliveryRecord, at: Optional[float] = None) -> None:
        route = self._route(self.stored_plan(), truck_id)
        stop = next((s for s in route.stops if s.key == rec.stop_id), None)
        if stop is None:
            raise NotFound(f"This stop is no longer on truck {route.truck_id}'s list. Open your stops again to see the current list.")
        collecting = stop.kind == "collect"
        key = f"{route.truck_id}:{stop.key}"
        # The day starts with loading at the depot; collections come on the way, after it (as the driver app shows).
        if collecting and planner.needs_loading(route) and not self.store.get("loading", route.truck_id, DoorEvent):
            raise Conflict("Load the truck at the depot first, then collect on the way.")
        # A truck drops only what it carries: loaded at its depot, collected on the way, or taken over on the road (a spare truck).
        if not collecting and route.via is None:
            if stop.order_id in planner.collected_here(route):
                if not self.store.get("deliveries", f"{route.truck_id}:{stop.order_id}-collect", Delivered):
                    raise Conflict(f"Collect {stop.shop}'s goods first: they are not on board yet.")
            elif not self.store.get("loading", route.truck_id, DoorEvent):
                raise Conflict("Load the truck at the depot first: the goods are not on board yet.")
        if self.store.get("deliveries", key, Delivered):
            raise Conflict(f"{stop.shop}'s goods have already been {'collected' if collecting else 'delivered'}.")
        # What was handed over is checked against what the truck carries for this shop, never taken from the phone as it is.
        on_board = {it.product.lower(): it for it in stop.items}
        counted: dict[str, float] = {}
        for line in rec.delivered:
            it = on_board.get(line.name.strip().lower())
            if it is None:
                raise Conflict(f"{line.name} is not part of the delivery to {stop.shop}.")
            if it.product.lower() in counted:
                raise Conflict(f"{it.product} is counted twice.")
            if line.delivered > it.quantity + 1e-9:
                raise Conflict(f"The truck carries {it.quantity:g} {it.unit} of {it.product} for {stop.shop}, not {line.delivered:g}.")
            counted[it.product.lower()] = line.delivered
        lines = [DeliveredLine(name=it.product, delivered=counted.get(it.product.lower(), 0), expected=it.quantity, unit=it.unit) for it in stop.items]
        when = hhmm(at if at is not None else live.now_minute())
        # The signature image is kept on its own, so the screens that list deliveries every few seconds stay light.
        self.store.put("signatures", key, Signature(shop=f"{stop.shop}, {stop.area}", received_by=rec.received_by, time=when, image=rec.signature))
        record = {**rec.model_dump(by_alias=True, exclude={"signature", "delivered"}), "delivered": [l.model_dump(by_alias=True) for l in lines], "signed": True}
        self.store.put("deliveries", key, Delivered(truck_id=route.truck_id, order_id=stop.key, time=when,
                                                    door_minutes=max(1, round(rec.door_seconds / 60)), record=record))
        short = [f"{l.name}: {l.delivered:g} of {l.expected:g} {l.unit}" for l in lines if l.delivered < l.expected]
        if short or rec.damaged:
            detail = "; ".join(short + (["goods reported damaged"] if rec.damaged else []))
            if collecting:
                self.add_event(when, f"Less was collected for {stop.shop}", f"{detail}. Handed over by {rec.received_by} at {stop.address}.")
            else:
                self.add_event(when, f"{stop.shop} received less than ordered", f"{detail}. Signed by {rec.received_by}. What was not taken stays on the truck.")

    def record_temperature(self, truck_id: str, temp_c: float, at: Optional[float] = None) -> TemperatureResult:
        """Keeps a reading of the truck's temperature. Freshness is worked out from it from now on. A reading above the
        safe limit raises a cooling problem for the dispatcher, unless one is already open for this truck; a normal reading
        after a cooling failure means the cooling works again (or the warm reading was a mistake)."""
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        minute = at if at is not None else live.now_minute()
        route.readings = [r for r in route.readings if r[0] <= minute][-(config.MAX_READINGS - 1):] + [(minute, temp_c)]
        done = {d.order_id: d for d in self.delivered() if d.truck_id == route.truck_id}
        limit = planner.alarm_limit(route.truck_type, [it for s in live.on_board(route, done) for it in s.items])
        failing = route.cooling_failed_minute is not None and route.cooling_restored_minute is None
        recovered = temp_c <= limit and failing and minute >= route.cooling_failed_minute  # type: ignore[operator]
        if recovered:
            route.cooling_restored_minute = minute
        self._save_plan(plan)
        if recovered:
            self.add_event(hhmm(minute), f"Cooling works again on truck {route.truck_id}",
                           f"Truck reads {temp_c:g} °C, within its limit of {limit:g} °C. Freshness is worked out with the cooling on from now.")
        if temp_c <= limit:
            return TemperatureResult(too_warm=False)
        if failing:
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
        delivered = self.delivered()
        done_ids = {d.order_id for d in delivered if d.truck_id == route.truck_id}
        sched = planner.schedule(route, self.store, ambient, minute, self._progress(route, delivered))
        _, position, _ = live.geometry(sched, minute, self.store)
        gps = self.store.get("positions", route.truck_id, TruckGps)
        if gps and 0 <= minute - gps.fix.minute <= config.GPS_FRESH_MINUTES:  # the phone knows better than the plan where the truck is
            position = gps.fix.position
        if not [s for s in route.stops if s.key not in done_ids] and kind in ("cooling", "traffic", "cannot-deliver"):
            raise Conflict("Every delivery on this truck is already made, so there is nothing on board to report about.")
        sit = replan.Situation(route, [s for s in route.stops if s.key in done_ids], [s for s in route.stops if s.key not in done_ids], position, minute)
        title, summary = replan.title(kind, route.truck_id, position, len(sit.left))
        if kind == "cannot-deliver" and sit.left:
            first = sit.left[0]
            summary = summary.replace("hand over the goods at the next stop", f"collect the goods for {first.shop} at {first.address}" if first.kind == "collect" else f"hand over the goods at {first.shop}")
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
        if sit.left:  # saved first: if another change clashes with it, nothing of this report is saved and the driver can send it again
            self._mark_on_route(plan, route, kind, sit)
        self.store.put("problems", problem.id, problem)
        for o, s in zip(options, stored):
            s.based_on = replan.shape(route)
            self.store.put("options", f"{problem.id}:{o.id}", s)
        if not options:  # nothing to decide; it goes straight into the day's record
            self.add_event(problem.raised_at, title, summary)
        return problem

    def _mark_on_route(self, plan: StoredPlan, route, kind: ProblemKind, sit) -> None:
        """Until someone decides, the plan shows what is happening: a broken truck stands still, a warm truck keeps driving,
        and a shop that could not take its goods moves to the end of the list, so the driver can carry on."""
        if kind == "breakdown":
            route.stops = sit.done + sit.left
            route.hold_position, route.hold_from, route.hold_until, route.hold_after = sit.position, sit.minute, None, len(sit.done)
        elif kind == "cooling":
            route.cooling_failed_minute, route.cooling_restored_minute = sit.minute, None
        elif kind == "traffic":
            route.slowdown_from, route.slowdown = sit.minute, config.TRAFFIC_SLOWDOWN
        elif kind == "cannot-deliver":
            stuck, rest = replan.stuck_and_rest(sit)
            route.stops = sit.done + rest + stuck
            planner.set_etas(route, planner.schedule(route, self.store, self.ambient(plan)))
        else:
            return
        self._save_plan(plan)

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
        # The option was worked out for the truck as it was when the problem was reported. It is applied only if that still holds.
        current = live.find_route(plan, routes.replace)
        why = None
        if current is None:
            why = f"truck {routes.replace} is no longer in today's plan"
        elif routes.based_on and replan.shape(current) != routes.based_on:
            why = f"truck {current.truck_id}'s stops or situation changed after this report"
        else:
            taken = next((r.truck_id for r in routes.routes if r.truck_id != routes.replace and live.find_route(plan, r.truck_id)), None)
            if taken:
                why = f"truck {taken} is already out on another route"
        if why or current is None:
            problem.options = []
            problem.summary += f" These options no longer apply: {why}. If it still matters, the driver can report it again."
            self.store.put("problems", problem.id, problem)
            raise Conflict(f"These options no longer apply: {why}. The report is kept as a note.")
        ambient = self.ambient(plan)
        for r in routes.routes:
            if r.truck_id == current.truck_id:  # what the driver sent after the report still counts
                r.readings = current.readings
                if r.cooling_failed_minute is not None and current.cooling_restored_minute is not None and current.cooling_restored_minute >= r.cooling_failed_minute:
                    r.cooling_restored_minute = current.cooling_restored_minute
            planner.set_etas(r, planner.schedule(r, self.store, ambient))
        i = plan.routes.index(current)
        plan.routes[i:i + 1] = routes.routes
        self._save_plan(plan)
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
        all_done = self.delivered()
        delivered = {(d.truck_id, d.order_id): d for d in all_done}
        total = done = on_time = fresh = 0
        lines = []
        cost = 0.0
        for r in plan.routes:
            progress = self._progress(r, all_done)
            sched = planner.schedule(r, self.store, ambient, now, progress)
            cost += planner.expected_cost(r, self.store, ambient, progress)
            status = live.status_of(r, sched, {o for t, o in delivered if t == r.truck_id}, now)
            n_done = 0
            for s, qs in zip(r.stops, sched.qualities):
                if s.kind != "drop":
                    continue
                total += 1
                d = delivered.get((r.truck_id, s.key))
                if d:
                    n_done += 1
                    on_time += planner.minute_of(d.time) <= s.window_until
                    fresh += min(qs) >= config.OK_QUALITY
            done += n_done
            extra = {"Broken down": " · broke down", "Cooling failed": " · cooling failed"}.get(status, "")
            lines.append(TruckLine(id=r.truck_id, text=f"{n_done} of {sum(s.kind == 'drop' for s in r.stops)} delivered · {sched.km:.0f} km{extra}"))
        cost = round(cost)
        diff = cost - plan.planned_cost
        note = "Same as planned" if abs(diff) < 1 else f"₹{abs(round(diff)):,} {'more' if diff > 0 else 'less'} than planned"
        events = sorted(self.store.all("events", SummaryEvent), key=lambda e: e.time)
        return DaySummary(delivered=f"{done} of {total}", on_time=f"{on_time} of {done}", fresh=f"{fresh} of {done}", cost=cost, cost_note=note, events=events, trucks=lines)

    # ---------------- Form helpers
    def check(self, items):
        return catalogue.check(items, self.products())
