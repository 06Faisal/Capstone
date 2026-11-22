"""Products, orders and the order form's checks. Part of Service (see __init__.py)."""
import datetime as dt
import uuid
from typing import Optional


from .. import catalogue, config, geo, live
from ..models import BulkResult, NewOrder, Order, Product, OrderView
from ..planner import StoredPlan

from .core import Conflict, NotFound


def day_of(order: Order, today: dt.date) -> dt.date:
    """The day an order is planned on: its own day, or today when that day has passed (carried over) or was never set."""
    return max(order.deliver_on or today, today)


class OrdersMixin:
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

    def due_orders(self) -> list[Order]:
        """Today's orders, newest first: those for today and those carried over from an earlier day. Later days wait."""
        today = live.today()
        return [o for o in self.orders() if day_of(o, today) == today]

    def _check_day(self, new: NewOrder, old: Optional[Order] = None) -> dt.date:
        """The day the order is for (today when not given), if orders may still be taken for it."""
        today = live.today()
        day = new.deliver_on or today
        if day < today and not (old and old.deliver_on == day):  # an order carried over keeps its first day
            raise Conflict(f"{day:%d %b %Y} has passed. Choose today or a later day.")
        if day > today + dt.timedelta(days=config.MAX_DAYS_AHEAD):
            raise Conflict(f"Orders can be entered up to {config.MAX_DAYS_AHEAD} days ahead.")
        planned_on = max(day, today)
        same_day = sum(1 for o in self.orders() if day_of(o, today) == planned_on and (old is None or o.id != old.id))
        if same_day >= config.MAX_ORDERS:
            raise Conflict(f"There are already {config.MAX_ORDERS} orders for {'today' if planned_on == today else f'{planned_on:%d %b}'}, the most one day can hold. Choose another day.")
        return day

    def add_order(self, new: NewOrder, order_id: Optional[str] = None) -> Order:
        day = self._check_day(new)
        if self.store.count("orders") >= config.MAX_ORDERS * 10:
            raise Conflict("There are too many orders waiting. Remove the ones that are no longer needed first.")
        order = Order(**new.model_dump(exclude={"deliver_on"}), deliver_on=day, id=order_id or uuid.uuid4().hex[:8], position=geo.locate(new.drop, self.store), **self._pickup(new.pickup))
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
        out, today = [], live.today()
        for o in self.orders():
            p = parts.get(o.id, [])
            finished = bool(p) and all(t for _, t in p)
            due = day_of(o, today) == today
            out.append(OrderView(**o.model_dump(), delivered_at=max(t for _, t in p) if finished else None, truck_ids=sorted({tr for tr, _ in p}) if due else [],  # type: ignore[type-var]
                                 due=due, carried_over=bool(o.deliver_on and o.deliver_on < today)))
        # Today's first, then later days in date order; newest first within a day.
        return sorted(out, key=lambda v: (0, today) if v.due else (1, v.deliver_on or today))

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
        day = self._check_day(new, old)
        position = old.position if new.drop.strip().lower() == old.drop.strip().lower() and old.position else geo.locate(new.drop, self.store)
        order = Order(**new.model_dump(exclude={"deliver_on"}), deliver_on=day, id=order_id, position=position, **self._pickup(new.pickup, old))
        self.store.put("orders", order_id, order)
        return order

    def remove_order(self, order_id: str) -> None:
        if order_id in self._delivered_order_ids(self.store.get("plan", "today", StoredPlan)):
            raise Conflict("This order has already been delivered. It moves to the history at the end of the day.")
        if not self.store.delete("orders", order_id):
            raise NotFound(f"No order {order_id}")

    # ---------------- Form helpers
    def check(self, items):
        return catalogue.check(items, self.products())
