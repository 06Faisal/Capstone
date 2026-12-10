"""What drivers send: positions, loading, deliveries and collections, temperatures. Part of Service (see __init__.py)."""
import uuid
from typing import Optional


from .. import config, geo, live, planner
from ..live import Delivered
from ..models import (DeliveredLine, Gps, GpsFix, DeliveryRecord, DoorEvent, LatLng, LoadingRecord, Permission, PermissionAsk, Route, Signature,
                      TemperatureResult)
from ..planner import PlanRoute, PlanStop, StoredPlan, hhmm

from .core import DEPOT_LABEL, Conflict, NotFound, NotThere, TruckGps

LOADING = "loading"  # the stop id a request to load at the depot uses


class DriverMixin:
    def driver_route(self, truck_id: str) -> Route:
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        done = {d.order_id: d for d in self.delivered() if d.truck_id == route.truck_id}
        gps = self.store.get("positions", route.truck_id, TruckGps)
        ev = self.store.get("loading", route.truck_id, DoorEvent)
        view = live.view_route(route, self.store, self.ambient(plan), done, live.now_minute(), gps.fix if gps else None, ev.time if ev else None, DEPOT_LABEL())
        view.load_position = self._load_position(plan, route)
        view.arrive_within_m = config.ARRIVE_WITHIN_M
        view.permissions = self._permissions_of(route.truck_id)
        return view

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
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        done_before = self.store.get("loading", route.truck_id, DoorEvent)
        if done_before:
            raise Conflict(f"Truck {route.truck_id} was already loaded at {done_before.time}.")
        if route.via is not None:
            raise Conflict(f"Truck {route.truck_id} takes its cargo over on the road, not at the depot.")
        if not planner.needs_loading(route):
            raise Conflict(f"Truck {route.truck_id} collects all its goods on the way; there is nothing to load at the depot.")
        minute = at if at is not None else live.now_minute()
        self._check_place(route, LOADING, self._load_position(plan, route), route.base or config.DEPOT_NAME, rec.position, minute)
        self.store.put("loading", route.truck_id, DoorEvent(place=f"Loading at {route.base or config.DEPOT_NAME}", time=hhmm(at if at is not None else live.now_minute()),
                                                            detail=f"{rec.stops_loaded} stops loaded", minutes=max(1, round(rec.door_seconds / 60))))

    def record_delivery(self, truck_id: str, rec: DeliveryRecord, at: Optional[float] = None) -> None:
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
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
        # Last, so an office allowance is used up only by a record that is otherwise accepted.
        minute = at if at is not None else live.now_minute()
        self._check_place(route, stop.key, stop.position, stop.shop, rec.position, minute)
        lines = [DeliveredLine(name=it.product, delivered=counted.get(it.product.lower(), 0), expected=it.quantity, unit=it.unit) for it in stop.items]
        when = hhmm(minute)
        # The signature image is kept on its own, so the screens that list deliveries every few seconds stay light.
        self.store.put("signatures", key, Signature(shop=f"{stop.shop}, {stop.area}", received_by=rec.received_by, time=when, image=rec.signature))
        record = {**rec.model_dump(by_alias=True, exclude={"signature", "delivered"}), "delivered": [l.model_dump(by_alias=True) for l in lines], "signed": True}
        self.store.put("deliveries", key, Delivered(truck_id=route.truck_id, order_id=stop.key, time=when,
                                                    door_minutes=max(1, round(rec.door_seconds / 60)), record=record))
        self._note_long_doors(plan, route, stop, rec.door_seconds / 60, when)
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

    def _note_long_doors(self, plan: StoredPlan, route: PlanRoute, stop: PlanStop, minutes: float, when: str) -> None:
        """Doors open much longer than usual at a stop warm the goods still on board for later stops: the office is told
        how much freshness that cost them (the plan's times and freshness already count every opening)."""
        if minutes < 2 * config.DOOR_MINUTES:
            return
        done = {d.order_id: d for d in self.delivered() if d.truck_id == route.truck_id}
        still = [s for s in live.on_board(route, done) if s.key != stop.key]
        if not still:
            return
        ambient = self.ambient(plan)
        effect = live.door_effect(still, planner.route_set_point(route), ambient[int(planner.minute_of(when) // 60) % 24], [minutes])[0]
        if effect.lost_pct >= 0.1:
            self.add_event(when, f"Doors open {round(minutes)} min at {stop.shop}",
                           f"The goods still on truck {route.truck_id} warmed up meanwhile and lost up to {effect.lost_pct:.2g}% freshness "
                           f"(most: {effect.product}). The usual is about {config.DOOR_MINUTES:g} minutes.")

    # ---------------- Being at the place
    def _load_position(self, plan: StoredPlan, route: PlanRoute) -> LatLng:
        """Where the truck is loaded: its own depot, or the main one."""
        truck = next((t for t in self.trucks() if t.id == route.truck_id), None)
        return truck.base_position if truck and truck.base_position else plan.depot

    def _check_place(self, route: PlanRoute, stop_id: str, place: LatLng, name: str, sent: Optional[GpsFix], minute: float) -> None:
        """Loading, collecting and delivering are recorded only where they happen: the phone must be within ARRIVE_WITHIN_M
        of the place (plus its own GPS uncertainty). Without that, an office allowance for this stop is needed; it is used up.
        The position the phone sent with the record counts (it may arrive later, without signal); otherwise its last fresh one."""
        if config.ARRIVE_WITHIN_M <= 0:
            return
        fix = (sent.lat, sent.lng, sent.accuracy_m) if sent else None
        if fix is None:
            gps = self.store.get("positions", route.truck_id, TruckGps)
            if gps and abs(minute - gps.fix.minute) <= config.GPS_FRESH_MINUTES:
                fix = (*gps.fix.position, gps.fix.accuracy_m)
        if fix is not None and fix[2] > config.GPS_VAGUE_M:  # a guess this rough (no GPS, only the mobile network) proves nothing
            fix = None
        if fix is not None:
            away = geo.haversine_km((fix[0], fix[1]), place) * 1000
            if away <= config.ARRIVE_WITHIN_M + min(fix[2], config.GPS_SLACK_M):
                return
        allowed = next((p for p in self._permissions_of(route.truck_id) if p.stop_id == stop_id and p.status == "allowed" and not p.used), None)
        if allowed:
            allowed.used = True
            self.store.put("permissions", allowed.id, allowed)
            self.add_event(hhmm(minute), f"Truck {route.truck_id} worked away from {allowed.place}, as allowed",
                           f"Allowed by {allowed.decided_by or 'the office'} at {allowed.decided_at}. Driver's reason: {allowed.reason}")
            return
        where = "Your phone's location is not known (switch on location, or wait for GPS)" if fix is None else f"Your phone shows you about {_distance(away)} from {name}"
        raise NotThere(f"{where}. Go to {name} first, or ask the office to allow it from this screen.")

    def _permissions_of(self, truck_id: str) -> list[Permission]:
        return [p for p in self.store.all("permissions", Permission, newest_first=True) if p.truck_id == truck_id]

    def ask_permission(self, truck_id: str, ask: PermissionAsk) -> Permission:
        """A driver asks to load, collect or deliver away from the place. One open request per stop."""
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        if ask.stop_id == LOADING:
            place, position, action = route.base or config.DEPOT_NAME, self._load_position(plan, route), "load"
            if self.store.get("loading", route.truck_id, DoorEvent):
                raise Conflict(f"Truck {route.truck_id} is already loaded.")
        else:
            stop = next((s for s in route.stops if s.key == ask.stop_id), None)
            if stop is None:
                raise NotFound(f"This stop is no longer on truck {route.truck_id}'s list.")
            if self.store.get("deliveries", f"{route.truck_id}:{stop.key}", Delivered):
                raise Conflict(f"{stop.shop}'s goods are already {'collected' if stop.kind == 'collect' else 'delivered'}.")
            place, position, action = stop.shop, stop.position, "collect" if stop.kind == "collect" else "deliver"
        mine = [p for p in self._permissions_of(route.truck_id) if p.stop_id == ask.stop_id and not p.used]
        if any(p.status in ("waiting", "allowed") for p in mine):
            raise Conflict("You already asked for this stop. The office's answer shows here as soon as it is given.")
        if len(self._permissions_of(route.truck_id)) >= config.MAX_PERMISSIONS_PER_DAY:
            raise Conflict("Too many requests from this truck today. Please call the office.")
        fix = ask.position
        if fix is None:
            gps = self.store.get("positions", route.truck_id, TruckGps)
            if gps and 0 <= live.now_minute() - gps.fix.minute <= config.GPS_FRESH_MINUTES:
                fix = GpsFix(lat=gps.fix.position[0], lng=gps.fix.position[1], accuracy_m=gps.fix.accuracy_m)
        distance = round(geo.haversine_km((fix.lat, fix.lng), position) * 1000) if fix else None
        permission = Permission(id=uuid.uuid4().hex[:8], truck_id=route.truck_id, stop_id=ask.stop_id, place=place, action=action,  # type: ignore[arg-type]
                                reason=ask.reason, distance_m=distance, asked_at=hhmm(live.now_minute()))
        self.store.put("permissions", permission.id, permission)
        return permission

    def permissions(self) -> list[Permission]:
        """Today's requests from drivers, newest first (the office's list). Only reads, like problems()."""
        plan, _ = self._load_plan()
        if plan is None or plan.date != live.today().isoformat():
            return []
        return self.store.all("permissions", Permission, newest_first=True)

    def decide_permission(self, permission_id: str, allow: bool, by: str) -> Permission:
        permission = self.store.get("permissions", permission_id, Permission)
        if not permission:
            raise NotFound("That request is no longer there. It may be from an earlier day.")
        if permission.status != "waiting":
            raise Conflict(f"This request was already {permission.status} by {permission.decided_by or 'the office'} at {permission.decided_at}.")
        permission.status, permission.decided_at, permission.decided_by = ("allowed" if allow else "refused"), hhmm(live.now_minute()), by
        self.store.put("permissions", permission.id, permission)
        return permission


def _distance(metres: float) -> str:
    return f"{metres / 1000:.1f} km" if metres >= 1000 else f"{round(metres / 10) * 10:.0f} m"
