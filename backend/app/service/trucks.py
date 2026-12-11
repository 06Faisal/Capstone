"""The fleet: adding, changing and switching off trucks, whether a truck is out with goods, and its driver's sign-in code. Part of Service (see __init__.py)."""
import datetime as dt
import hashlib
import hmac
import secrets
import time
from typing import Optional

from .. import auth, config, geo, live
from ..models import DoorEvent, DriverAccess, DriverCode, NewTruck, SignInAnswer, SignInRequest, SignInRequestView, SignInTicket, Truck, TruckView
from ..planner import PlanRoute

from .core import Conflict, NotFound


class TrucksMixin:
    def trucks(self) -> list[Truck]:
        return self.store.all("trucks", Truck)

    def trucks_view(self) -> list[TruckView]:
        access = {k: self.store.get("driver_access", k, DriverAccess) for k in self.store.keys("driver_access")}
        now = time.time()

        def waiting(a: Optional[DriverAccess]) -> Optional[str]:
            return _hhmm(a.expires) if a and not a.used and a.expires and a.expires > now else None
        def signed(a: Optional[DriverAccess]) -> bool:  # a phone is signed in: a code was used, or the office let one in
            return bool(a and (a.used or a.expires is None))
        return [TruckView(**t.model_dump(), driver_sign_in=signed(access.get(t.id)), code_waiting_until=waiting(access.get(t.id))) for t in self.trucks()]

    # ---- drivers' sign-in codes
    def new_driver_code(self, truck_id: str) -> DriverCode:
        """A new code for the truck's driver. Any phone signed in with the old one is signed out at its next request."""
        if not self.store.get("trucks", truck_id, Truck):
            raise NotFound(f"No truck {truck_id}")
        code, salt = auth.new_driver_code(), secrets.token_hex(16)
        expires = time.time() + config.DRIVER_CODE_MINUTES * 60
        access = DriverAccess(salt=salt, hash=auth.hash_code(code, salt), version=secrets.token_hex(8), created_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                              expires=expires)
        self.store.put("driver_access", truck_id, access)
        return DriverCode(truck_id=truck_id, code=code, runs_out_at=_hhmm(expires))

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
        if access.used or (access.expires is not None and access.expires <= time.time()):
            raise CodeSpent("This code has run out or was already used. Ask the office for a new one, or press “Ask the office to let me in”.")
        access.used = True  # a code works once: the phone it signed in stays signed in, a second phone needs a new code
        self.store.put("driver_access", truck.id, access)
        return auth.Who("driver", truck.id, access.version)

    # ---------------- Signing in without a code: the phone asks, the office allows
    def ask_sign_in(self, truck_id: str, device: str) -> SignInTicket:
        truck = next((t for t in self.trucks() if t.id.lower() == truck_id.strip().lower()), None)
        if not truck:
            raise NotFound(f"There is no truck “{truck_id.strip()[:40]}”. Check the number with the office.")
        waiting = [r for r in self._sign_in_requests() if r.truck_id == truck.id and r.status == "waiting"]
        if len(waiting) >= config.MAX_SIGN_IN_REQUESTS:
            raise Conflict("Several phones are already waiting to sign in as this truck. Please call the office.")
        secret = secrets.token_urlsafe(24)
        # Four digits, read out over the phone: if two phones ask for one truck at once, the office lets in the one whose number
        # the driver reads out. Never the same number as another phone waiting for this truck, so they cannot be mixed up.
        taken = {r.number for r in waiting}
        number = next(n for n in iter(lambda: f"{secrets.randbelow(9000) + 1000}", None) if n not in taken)
        req = SignInRequest(id=secrets.token_hex(6), truck_id=truck.id, secret_hash=_digest(secret), number=number,
                            asked_at=time.time(), device=device[:60])
        self.store.put("sign_in_requests", req.id, req)
        return SignInTicket(id=req.id, secret=secret, truck_id=truck.id, number=req.number, seconds_left=int(config.DRIVER_CODE_MINUTES * 60))

    def sign_in_answer(self, request_id: str, secret: str) -> tuple[SignInAnswer, Optional[auth.Who]]:
        """What the office answered the phone that asked (only that phone: it holds the secret). Allowed once: the phone is
        signed in as the truck's driver, alongside any phone already signed in."""
        req = self.store.get("sign_in_requests", request_id, SignInRequest)
        if not req or not hmac.compare_digest(req.secret_hash, _digest(secret)):
            return SignInAnswer(status="expired", message="This request is no longer there. Ask again."), None
        if req.status == "refused":
            return SignInAnswer(status="refused", message="The office did not let this phone in. Please call the office."), None
        if req.status == "allowed":
            access = self.store.get("driver_access", req.truck_id, DriverAccess)
            if access is None:  # the truck had no sign-in yet: one is made, with no code anyone could type
                salt = secrets.token_hex(16)
                access = DriverAccess(salt=salt, hash=auth.hash_code(secrets.token_hex(16), salt), version=secrets.token_hex(8),
                                      created_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), used=True)
                self.store.put("driver_access", req.truck_id, access)
            req.status = "used"
            self.store.put("sign_in_requests", req.id, req)
            return SignInAnswer(status="allowed"), auth.Who("driver", req.truck_id, access.version)
        if req.status == "used" or _expired(req):
            return SignInAnswer(status="expired", message="Nobody answered in time. Ask again, or call the office."), None
        return SignInAnswer(status="waiting"), None

    def sign_in_requests(self) -> list[SignInRequestView]:
        """Phones waiting for the office to let them in, newest first."""
        drivers = {t.id: t.driver for t in self.trucks()}
        now = time.time()
        waiting = [r for r in sorted(self._sign_in_requests(), key=lambda r: -r.asked_at) if r.status == "waiting" and not _expired(r)]
        per_truck = {t: sum(1 for r in waiting if r.truck_id == t) for t in {r.truck_id for r in waiting}}
        return [SignInRequestView(id=r.id, truck_id=r.truck_id, driver=drivers.get(r.truck_id, ""), number=r.number, asked_at=_hhmm(r.asked_at), device=r.device,
                                  seconds_left=max(0, int(r.asked_at + config.DRIVER_CODE_MINUTES * 60 - now)), others_asking=per_truck[r.truck_id] - 1)
                for r in waiting]

    def decide_sign_in(self, request_id: str, allow: bool, by: str) -> SignInRequest:
        req = self.store.get("sign_in_requests", request_id, SignInRequest)
        if not req or _expired(req) and req.status == "waiting":
            raise NotFound("This request has run out. The driver can ask again.")
        if req.status != "waiting":
            raise Conflict("This request was already answered.")
        req.status, req.decided_by = ("allowed" if allow else "refused"), by
        self.store.put("sign_in_requests", req.id, req)
        return req

    def _sign_in_requests(self) -> list[SignInRequest]:
        """Today's requests; older ones (anything past an hour) are cleared as they are read."""
        out = []
        for r in self.store.all("sign_in_requests", SignInRequest):
            if time.time() - r.asked_at > 3600:
                self.store.delete("sign_in_requests", r.id)
            else:
                out.append(r)
        return out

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


class CodeSpent(Exception):
    """The code is right, but it ran out or was used already."""


def _hhmm(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch, live.IST).strftime("%H:%M")


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _expired(req: SignInRequest) -> bool:
    return time.time() - req.asked_at > config.DRIVER_CODE_MINUTES * 60
