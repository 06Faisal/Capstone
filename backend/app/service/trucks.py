"""The fleet: adding, changing and switching off trucks, whether a truck is out with goods, and its driver's sign-in code. Part of Service (see __init__.py)."""
import datetime as dt
import secrets
from typing import Optional

from .. import auth, config, geo, live
from ..models import DoorEvent, DriverAccess, DriverCode, NewTruck, Truck, TruckView
from ..planner import PlanRoute

from .core import Conflict, NotFound


class TrucksMixin:
    def trucks(self) -> list[Truck]:
        return self.store.all("trucks", Truck)

    def trucks_view(self) -> list[TruckView]:
        with_code = {a for a in self.store.keys("driver_access")}
        return [TruckView(**t.model_dump(), driver_sign_in=t.id in with_code) for t in self.trucks()]

    # ---- drivers' sign-in codes
    def new_driver_code(self, truck_id: str) -> DriverCode:
        """A new code for the truck's driver. Any phone signed in with the old one is signed out at its next request."""
        if not self.store.get("trucks", truck_id, Truck):
            raise NotFound(f"No truck {truck_id}")
        code, salt = auth.new_driver_code(), secrets.token_hex(16)
        access = DriverAccess(salt=salt, hash=auth.hash_code(code, salt), version=secrets.token_hex(8), created_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        self.store.put("driver_access", truck_id, access)
        return DriverCode(truck_id=truck_id, code=code)

    def remove_driver_code(self, truck_id: str) -> None:
        if not self.store.delete("driver_access", truck_id):
            raise NotFound(f"Truck {truck_id} has no driver sign-in")

    def driver_sign_in(self, truck_id: str, code: str) -> Optional[auth.Who]:
        """The driver of `truck_id` (any case, as typed) if `code` is theirs."""
        truck = next((t for t in self.trucks() if t.id.lower() == truck_id.strip().lower()), None)
        access = truck and self.store.get("driver_access", truck.id, DriverAccess)
        if not truck or not access:
            auth.hash_code(code, "00" * 16)  # the same work either way, so the answer's timing does not say which trucks have codes
            return None
        if not secrets.compare_digest(auth.hash_code(code, access.salt), access.hash):
            return None
        return auth.Who("driver", truck.id, access.version)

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
        self.store.delete("driver_access", truck_id)  # its driver is signed out too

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
