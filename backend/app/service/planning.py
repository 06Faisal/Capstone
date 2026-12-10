"""The day's plan: when it is made again, how it is saved safely, and changes made by hand. Part of Service (see __init__.py)."""
import datetime as dt
from typing import Optional

from pydantic import ValidationError

from .. import catalogue, config, geo, live, planner
from ..live import Delivered
from ..models import StopMove, DoorEvent, Permission, Plan, Prices, Problem, Product
from ..planner import PlanRoute, StoredPlan, hhmm

from .core import DAY_COLLECTIONS, DEPOT_LABEL, Conflict, NotFound, TruckGps, log


class PlanningMixin:
    # ---------------- The plan
    def _plan_key(self) -> str:
        return planner.plan_key(list(reversed(self.due_orders())), self.trucks(), live.today(), self.store.all("products", Product), self.prices_or_none())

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
        for o in reversed(self.due_orders()):  # orders for a later day wait for their day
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
        plan.key = planner.plan_key(orders, trucks, today, self.store.all("products", Product), self.prices_or_none())

        if not self.store.replace_if("plan", "today", plan, raw):
            again, _ = self._load_plan()  # another copy of the server planned at the same moment: its plan stands
            if again is None:
                raise Conflict("The plan was being made from another screen at the same moment. Please try again.")
            return again
        plan._saved = plan.model_dump_json(by_alias=True)
        kept = {r.truck_id: (self.store.get("loading", r.truck_id, DoorEvent), self.store.get("positions", r.truck_id, TruckGps)) for r in carried}
        # Drivers' requests to work away from a place hold for the whole day, also when the office plans it again.
        requests = self.store.all("permissions", Permission) if old is not None and old.date == today.isoformat() else []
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
        for p in requests:
            self.store.put("permissions", p.id, p)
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

    def preview(self, day: dt.date) -> Plan:
        """A draft plan for a later day, from the orders entered for it so far, so the office can see in advance whether
        they fit the fleet. Nothing is saved and drivers see nothing: the real plan is made on the day itself, with that
        day's trucks, orders and traffic. Every truck counts as available (today's switches are for today only)."""
        today = live.today()
        if day <= today:
            raise Conflict("For today, see the plan itself.")
        if day > today + dt.timedelta(days=config.MAX_DAYS_AHEAD):
            raise Conflict(f"Orders can be entered up to {config.MAX_DAYS_AHEAD} days ahead.")
        orders = [o for o in reversed(self.orders()) if o.deliver_on == day]
        trucks = [t.model_copy(update={"available_today": True}) for t in self.trucks()]
        draft = planner.build(orders, trucks, day, self.store, self.products(), live_traffic=False)
        ambient = geo.hourly_temperature(draft.depot, day, self.store)
        view = live.view_plan(draft, self.store, ambient, [], float(config.DAY_START_MINUTE), DEPOT_LABEL())
        dispatch = planner.minute_of(config.DISPATCH_TIME)
        view.conditions = view.conditions.model_copy(update={"traffic": "typical", "outside_now_c": round(ambient[int(dispatch // 60) % 24], 1)})
        return view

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

    # ---------------- The office's own prices (optional)
    def prices(self) -> Prices:
        return self.prices_or_none() or Prices()

    def prices_or_none(self) -> Optional[Prices]:
        p = self.store.get("settings", "prices", Prices)
        return p if p and (p.per_km is not None or p.per_late_minute is not None or p.per_crate is not None) else None

    def set_prices(self, prices: Prices) -> Prices:
        """Entered prices show the day in ₹ and steer the planner (all three are needed for ₹ amounts). Like a change of
        orders, the plan is made again with them: at once before the day starts, when the office chooses after that."""
        self.store.put("settings", "prices", prices)
        planner.forget_rates()
        return prices
