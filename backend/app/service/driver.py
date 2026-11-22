"""What drivers send: positions, loading, deliveries and collections, temperatures. Part of Service (see __init__.py)."""
from typing import Optional


from .. import config, live, planner
from ..live import Delivered
from ..models import DeliveredLine, Gps, GpsFix, DeliveryRecord, DoorEvent, LoadingRecord, Route, Signature, TemperatureResult
from ..planner import hhmm

from .core import DEPOT_LABEL, Conflict, NotFound, TruckGps


class DriverMixin:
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
        # Kept in time order. A reading sent late (the phone had no signal) goes in its place; it never removes later ones.
        route.readings = sorted([*route.readings, (minute, temp_c)], key=lambda r: r[0])[-config.MAX_READINGS:]
        done = {d.order_id: d for d in self.delivered() if d.truck_id == route.truck_id}
        limit = planner.alarm_limit(route.truck_type, [it for s in live.on_board(route, done) for it in s.items])
        failing = route.cooling_failed_minute is not None and route.cooling_restored_minute is None
        newest = minute >= route.readings[-1][0]  # a late reading from before newer ones says nothing about the truck now
        recovered = temp_c <= limit and failing and newest and minute >= route.cooling_failed_minute  # type: ignore[operator]
        if recovered:
            route.cooling_restored_minute = minute
        self._save_plan(plan)
        if recovered:
            self.add_event(hhmm(minute), f"Cooling works again on truck {route.truck_id}",
                           f"Truck reads {temp_c:g} °C, within its limit of {limit:g} °C. Freshness is worked out with the cooling on from now.")
        if temp_c <= limit:
            return TemperatureResult(too_warm=False)
        if failing or not newest:
            return TemperatureResult(too_warm=True)
        note = f"Truck reads {temp_c:g} °C; it should stay at or below {limit:g} °C."
        return TemperatureResult(too_warm=True, problem=self.report_problem(route.truck_id, "cooling", note, at=minute))

    def signature(self, truck_id: str, order_id: str) -> Signature:
        sig = self.store.get("signatures", f"{truck_id}:{order_id}", Signature)
        if not sig:
            raise NotFound("No signature for this delivery")
        return sig
