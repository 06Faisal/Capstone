"""What each endpoint does. Keeps the stored plan in step with orders and trucks, and records what happens during the day.

Service is made of one part per area, each in its own file; they share the store and call each other through `self`:
orders (products, orders), trucks (the fleet), planning (the day's plan), driver (what drivers send),
problems (problems on the road) and history (the day report and the filed days)."""
from ..store import Store
from .core import Conflict, NotFound, TruckGps, phone_time, one_at_a_time
from .driver import DriverMixin
from .history import HistoryMixin
from .orders import OrdersMixin
from .planning import PlanningMixin
from .problems import ProblemsMixin
from .trucks import TrucksMixin

__all__ = ["Conflict", "NotFound", "Service", "TruckGps", "phone_time"]


@one_at_a_time
class Service(OrdersMixin, TrucksMixin, PlanningMixin, DriverMixin, ProblemsMixin, HistoryMixin):
    def __init__(self, store: Store):
        self.store = store
