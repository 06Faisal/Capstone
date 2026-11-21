"""The fleet: adding, changing and switching off trucks, and whether a truck is out with goods. Part of Service (see __init__.py)."""
from .. import config, geo, live
from ..models import DoorEvent, NewTruck, Truck
from ..planner import PlanRoute

from .core import Conflict, NotFound


class TrucksMixin:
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
