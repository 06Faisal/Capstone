"""What the service parts share: errors, the time a phone gave, and running one change at a time."""
import functools
import logging
import threading
from typing import Optional


from .. import config, live, planner
from ..models import Gps, Model

log = logging.getLogger("coldchain.service")
DEPOT_LABEL = lambda: f"{config.DEPOT_NAME}, {config.CITY}"  # noqa: E731  # the main depot as the screens name it
DAY_COLLECTIONS = ("plan", "problems", "options", "deliveries", "loading", "events", "signatures", "positions", "permissions")


class TruckGps(Model):
    truck_id: str
    fix: Gps


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class NotThere(Conflict):
    """The phone is not at the place the driver wants to load, collect or deliver at. The app offers to ask the office."""


def phone_time(at: Optional[str]) -> Optional[float]:
    """The time the phone says something happened, for a record sent later because there was no signal.
    Only within the last 12 hours and not in the future; otherwise (or without one) the server's time is used."""
    if not at:
        return None
    minute, now = planner.minute_of(at), live.now_minute()
    return minute if 0 <= now - minute <= 12 * 60 else None


def one_at_a_time(cls):
    """Requests arrive on several threads; each public method runs alone so the plan is never rebuilt or changed twice at once.
    Covers the methods of every part the class is made of (its mixins), not only those written in the class itself."""
    lock = threading.RLock()
    seen: set[str] = set()
    for klass in cls.__mro__[:-1]:  # the class, then its parts; not `object`
        for name, fn in list(vars(klass).items()):
            if callable(fn) and not name.startswith("_") and name not in seen:
                seen.add(name)

                def wrap(f):
                    @functools.wraps(f)
                    def run(*a, **k):
                        with lock:
                            return f(*a, **k)
                    return run
                setattr(cls, name, wrap(fn))
    return cls
