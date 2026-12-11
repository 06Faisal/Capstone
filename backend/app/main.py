"""HTTP API for the Cold-Chain Console. Run: uvicorn app.main:app --reload  (docs at /docs while developing)."""
import datetime as dt
import json
import logging
import re
import time
import typing
from contextlib import asynccontextmanager
from typing import Annotated, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import Field

from . import ai, auth, catalogue, config, live, observability
from .models import (AuditEntry, Availability, BulkResult, GpsFix, StopMove, HistoryDay, OrderView, Category, CheckItem, CheckResult, Choice, DaySummary, DeliveryRecord, DoorEvent, LoadingRecord, Login, DriverCode, DriverLogin, Meta, NewOrder, NewTruck,
                     NewUser, Key, Option, Order, PasswordChange, PasswordReset, Plan, Problem, ProblemReport, Product, Route, Session, Signature, TemperatureRecord, TraitsQuestion, TraitsSuggestion, TemperatureResult, Truck, TruckId, TruckView, Unit,
                     SignInAlert, User, UserChange, Username)
from .models import Permission, PermissionAsk, PermissionDecision, Prices, SignInAnswer, SignInAsk, SignInRequestView, SignInTicket, SignInWait
from .service.trucks import CodeSpent
from .service import Conflict, NotFound, NotThere, Service, phone_time
from .store import Store

log = logging.getLogger("coldchain.api")
ONCE_KEY = re.compile(r"[A-Za-z0-9-]{8,64}")

FIELD_NAMES = {"capacity": "How many crates it holds", "id": "Truck name", "driver": "Driver's name", "shop": "Deliver to", "drop": "Drop location",
               "pickup": "Pick-up location", "quantity": "Quantity", "halfLifeHours": "Freshness halves after", "storageMinC": "Keep at least",
               "storageMaxC": "Keep at most", "deliverFrom": "Deliver from", "deliverUntil": "Deliver until", "packedOn": "Packed on", "product": "Product name",
               "name": "Name", "receivedBy": "Received by", "tempC": "Temperature", "lat": "Latitude", "lng": "Longitude", "note": "Note", "password": "Password", "items": "Products",
               "username": "Username", "access": "Access", "deliverOn": "Delivery date", "new": "New password", "current": "Current password"}


def _plain(errors: list[dict]) -> str:
    """One sentence a person can act on, from the first thing wrong with what was sent."""
    e = errors[0]
    field = next((p for p in reversed(e.get("loc", ())) if isinstance(p, str) and p != "body"), "")
    msg = str(e.get("msg", "is not valid")).removeprefix("Value error, ")
    if e.get("type") == "value_error" or not field:
        return msg if msg.endswith(".") else msg + "."
    msg = msg.replace("Input should be", "must be").replace("String should", "must").replace("List should", "must")
    if e.get("type") == "string_pattern_mismatch":
        msg = "contains characters that are not allowed"
    return f"{FIELD_NAMES.get(field, field)} {msg[0].lower() + msg[1:]}."


def create_app(store: Store | None = None) -> FastAPI:
    observability.setup()
    svc = Service(store or Store())

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        svc.store.close()  # the server is stopping: give the database connection back

    docs = None if auth.required() else "/docs"  # the API description is only served on a developer's own computer

    app = FastAPI(lifespan=lifespan, title="Cold-Chain Console API", version="2.1", docs_url=docs, redoc_url=None, openapi_url="/openapi.json" if docs else None,
                  dependencies=[Depends(auth.guard(svc.store))],
                  description="Plans refrigerated deliveries with OR-Tools, tracks freshness with the Arrhenius model and compares recovery options after problems on the road.")
    if config.CORS_ORIGINS:
        app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"],
                           allow_headers=["Content-Type", "Idempotency-Key", "X-Request-ID"], expose_headers=["X-Request-ID"])
    app.state.service = svc

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"  # answers hold the day's data; nothing in between may keep a copy
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.middleware("http")
    async def _once(request: Request, call_next):
        """A change sent again with the same Idempotency-Key (the driver app resending after losing signal) is not made twice:
        the first answer is given again. Only for a caller who may make the change at all."""
        key = request.headers.get("idempotency-key", "")
        signed = auth.who(request, svc.store) if request.method == "POST" and ONCE_KEY.fullmatch(key) else None
        if signed is None:
            return await call_next(request)
        key = f"{signed.scope}:{key}"  # kept per sign-in: one phone's saved answers are never given to another
        if not svc.store.once_reserve(key):
            seen = svc.store.once_get(key)
            if isinstance(seen, dict):  # made before: the same answer again
                return Response(content=seen["body"], status_code=seen["status"], media_type="application/json")
            return Response(content=json.dumps({"detail": "This change is already being made."}), status_code=409, media_type="application/json")
        response = await call_next(request)
        if not 200 <= response.status_code < 300:
            svc.store.once_release(key)  # not made: sending it again may succeed
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])  # type: ignore[attr-defined]
        svc.store.once_put(key, {"status": response.status_code, "body": body.decode()})
        return Response(content=body, status_code=response.status_code, headers=dict(response.headers), media_type=response.media_type)

    # Added last, so it runs first: every request (also ones answered by the steps above) gets an id and a log line,
    # and an unexpected error is answered here, with that id as its reference.
    @app.middleware("http")
    async def _trace(request: Request, call_next):
        rid = observability.new_request_id(request.headers.get("x-request-id"))
        token = observability.request_id.set(rid)
        started = time.perf_counter()
        status = 500
        try:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("Unhandled error on %s %s", request.method, request.scope.get("path"))
                response = JSONResponse(status_code=500, content={"detail": f"Something went wrong on the server. Nothing was changed; please try again. (Reference {rid})"})
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            observability.log_request(request.method, request.scope.get("path", ""), status, started)
            observability.request_id.reset(token)

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, e: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(e)})

    @app.exception_handler(Conflict)
    async def _conflict(_: Request, e: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(e)})

    @app.exception_handler(NotThere)
    async def _not_there(_: Request, e: NotThere):
        # The driver app recognises "not-there" and offers to ask the office for permission.
        return JSONResponse(status_code=409, content={"detail": str(e), "code": "not-there"})

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": _plain(e.errors())})

    def note(request: Request, action: str, detail: str = "") -> None:
        """One line in the activity log for a change that was made, naming who made it (see service/users.py)."""
        svc.audit(getattr(request.state, "who", None), action, detail, auth.client_address(request))

    # ---- signing in
    @app.get("/auth/session", tags=["access"])
    def session(request: Request) -> Session:
        signed = auth.who(request, svc.store)
        office = signed is not None and signed.role == "office"
        return Session(signed_in=signed is not None, required=auth.required(), role=signed and signed.role, truck_id=(signed.truck or None) if signed else None,
                       username=signed.user if office else None, name=(signed.name or signed.user) if office else None, access=signed.access if office else None)  # type: ignore[arg-type, union-attr]

    @app.post("/auth/login", tags=["access"], status_code=204)
    def login(body: Login, request: Request, response: Response) -> None:
        """Office staff sign in with their username and password; the owner with `owner` (or no username) and APP_PASSWORD."""
        auth.limit(svc.store, request, "login")
        signed = svc.office_sign_in(body.username, body.password)
        if not signed:
            typed = body.username.strip().lower()[:40] or config.OWNER_USERNAME
            svc.audit(None, "Refused sign-in", f"Wrong username or password for “{typed}”.", auth.client_address(request), actor=typed)
            raise HTTPException(401, "That username and password do not match.")
        auth.set_cookie(response, signed)
        svc.audit(signed, "Signed in", "", auth.client_address(request))

    @app.post("/auth/driver-login", tags=["access"], status_code=204)
    def driver_login(body: DriverLogin, request: Request, response: Response) -> None:
        """A driver signs in with their truck's number and the code from the office; the phone then sees only that truck."""
        auth.limit(svc.store, request, "login")
        try:
            signed = svc.driver_sign_in(body.truck_id, body.code)
        except CodeSpent as e:
            svc.audit(None, "Refused driver sign-in", f"Code for truck “{body.truck_id.strip()[:40]}” ran out or was used.", auth.client_address(request), actor="driver")
            raise HTTPException(401, str(e)) from None
        if not signed:
            svc.audit(None, "Refused driver sign-in", f"Wrong code for truck “{body.truck_id.strip()[:40]}”.", auth.client_address(request), actor="driver")
            raise HTTPException(401, "That truck number and code do not match. Check them with the office.")
        auth.set_cookie(response, signed)
        svc.audit(signed, "Driver signed in", f"Truck {signed.truck}", auth.client_address(request))

    @app.post("/auth/driver-request", tags=["access"], status_code=201)
    def ask_sign_in(body: SignInAsk, request: Request) -> SignInTicket:
        """A driver's phone asks the office to let it in as a truck's driver (no code). The answer is collected below."""
        auth.limit(svc.store, request, "login")
        ticket = svc.ask_sign_in(body.truck_id, _device(request.headers.get("user-agent", "")))
        svc.audit(None, "Phone asked to sign in", f"Truck {ticket.truck_id}, number {ticket.number}", auth.client_address(request), actor="driver")
        return ticket

    @app.post("/auth/driver-request/{request_id}/wait", tags=["access"])
    def sign_in_answer(request_id: Key, body: SignInWait, request: Request, response: Response) -> SignInAnswer:
        """The asking phone checks for the office's answer; once allowed, this signs it in."""
        auth.limit(svc.store, request, "sign-in-wait")
        answer, signed = svc.sign_in_answer(request_id, body.secret)
        if signed:
            auth.set_cookie(response, signed)
            svc.audit(signed, "Driver signed in", f"Truck {signed.truck}, let in by the office", auth.client_address(request))
        return answer

    @app.get("/sign-in-requests", tags=["office"])
    def sign_in_requests() -> list[SignInRequestView]:
        """Phones waiting to be let in as a truck's driver."""
        return svc.sign_in_requests()

    @app.post("/sign-in-requests/{request_id}/decide", tags=["office"], status_code=204)
    def decide_sign_in(request_id: Key, body: PermissionDecision, request: Request) -> None:
        """Let a driver's phone in (or not). Check the number on the driver's phone first, if unsure."""
        who = getattr(request.state, "who", None)
        req = svc.decide_sign_in(request_id, body.allow, (who.name or who.user or "the office") if who else "the office")
        note(request, "Let a driver's phone in" if body.allow else "Refused a driver's phone", f"Truck {req.truck_id}, number {req.number}")

    @app.post("/auth/logout", tags=["access"], status_code=204)
    def logout(request: Request, response: Response) -> None:
        """Signs this device out. The sign-in is also ended on the server, so a copy of the cookie no longer works."""
        if auth.required():
            auth.revoke(auth.read_token(request.cookies.get(auth.COOKIE)), svc.store)
        auth.clear_cookie(response)

    @app.post("/auth/logout-everywhere", tags=["access"], status_code=204)
    def logout_everywhere(request: Request, response: Response) -> None:
        """Signs this account out on every device, this one too (for a lost laptop or phone)."""
        svc.sign_out_everywhere(request.state.who)
        auth.clear_cookie(response)
        note(request, "Signed out on every device")

    @app.post("/auth/password", tags=["access"], status_code=204)
    def change_password(body: PasswordChange, request: Request, response: Response) -> None:
        """Changes the signed-in person's own password. Their other devices are signed out; this one stays signed in."""
        auth.limit(svc.store, request, "login")  # it tests a password, so it counts like signing in
        auth.set_cookie(response, svc.change_password(request.state.who, body))
        note(request, "Changed own password")

    # ---- accounts (admin only, see auth.office_may)
    @app.get("/users", tags=["accounts"])
    def users() -> list[User]:
        return svc.users()

    @app.post("/users", tags=["accounts"], status_code=201)
    def add_user(body: NewUser, request: Request) -> User:
        """A new account for someone in the office, with a first password they change after signing in."""
        user = svc.add_user(body, request.state.who)
        note(request, "Added an account", f"{user.username} ({user.name}), {user.access}")
        return user

    @app.put("/users/{username}", tags=["accounts"])
    def change_user(username: Username, body: UserChange, request: Request) -> User:
        """Changes someone's name or access, or switches their account off (they are signed out at once)."""
        user = svc.change_user(username, body, request.state.who)
        note(request, "Changed an account", f"{user.username}: {user.access}{', switched off' if user.disabled else ''}")
        return user

    @app.post("/users/{username}/password", tags=["accounts"], status_code=204)
    def reset_password(username: Username, body: PasswordReset, request: Request) -> None:
        """Sets a new password for someone who forgot theirs. Every device of theirs is signed out."""
        svc.reset_password(username, body.password)
        note(request, "Set a new password", username)

    @app.delete("/users/{username}", tags=["accounts"], status_code=204)
    def remove_user(username: Username, request: Request) -> None:
        svc.remove_user(username, request.state.who)
        note(request, "Removed an account", username)

    @app.get("/audit/sign-ins", tags=["accounts"])
    def sign_in_alert() -> SignInAlert:
        """Refused sign-ins in the last 24 hours. Admins are warned on every screen when there are many."""
        return svc.sign_in_alert()

    @app.get("/audit", tags=["accounts"])
    def audit_log() -> list[AuditEntry]:
        """The activity log, newest first: every office change, sign-in and refused sign-in."""
        return svc.audit_log()

    # ---- reference data
    @app.get("/health", tags=["reference"])
    def health(response: Response) -> dict:
        """For uptime monitors: ok only when the database answers too."""
        try:
            svc.store._run("SELECT 1", (), "one")
            return {"status": "ok", "database": "ok"}
        except Exception:
            log.exception("Health check: the database did not answer")
            response.status_code = 503
            return {"status": "failing", "database": "not answering"}

    @app.get("/meta", tags=["reference"])
    def meta() -> Meta:
        return Meta(units=list(typing.get_args(Unit)), categories=list(typing.get_args(Category)),
                    truck_types=[Option(id=k, label=v) for k, v in catalogue.TRUCK_LABEL.items()],
                    depot_name=f"{config.DEPOT_NAME}, {config.CITY}", date=live.today().isoformat(),
                    dispatch_time=config.DISPATCH_TIME, day_starts_at=config.DAY_STARTS_AT)

    @app.get("/products", tags=["reference"])
    def products() -> list[Product]:
        return svc.products()

    @app.post("/products", tags=["reference"], status_code=201)
    def add_product(p: Product, request: Request) -> Product:
        saved = svc.add_product(p)
        note(request, "Saved a product", saved.name)
        return saved

    @app.post("/products/traits", tags=["reference"])
    def traits(q: TraitsQuestion) -> TraitsSuggestion:
        """Suggested properties of a product typed in for the first time (Gemini when set up, otherwise the usual ones for its kind)."""
        known = catalogue.find(q.name, svc.products())
        if known:
            return TraitsSuggestion(**{f: getattr(known, f) for f in ai.FIELDS}, source="list")
        return ai.suggest(q.name, q.category, svc.store)

    @app.post("/check", tags=["reference"])
    def check(items: Annotated[list[CheckItem], Field(max_length=config.MAX_ITEMS_PER_ORDER)]) -> CheckResult:
        """Which truck each line needs, what it must be kept apart from, and clashes inside one delivery."""
        return svc.check(items)

    # ---- office
    @app.get("/orders", tags=["office"])
    def orders() -> list[OrderView]:
        return svc.orders_view()

    @app.post("/orders", tags=["office"], status_code=201)
    def add_order(o: NewOrder, request: Request) -> Order:
        order = svc.add_order(o)
        note(request, "Added an order", f"{order.shop} ({order.id}), {order.deliver_on:%d %b} {order.deliver_from} to {order.deliver_until}")
        return order

    @app.post("/orders/bulk", tags=["office"])
    def add_orders(orders: Annotated[list[NewOrder], Field(min_length=1, max_length=config.BULK_ORDERS)], request: Request) -> BulkResult:
        """Several orders at once, from an uploaded list (sent in groups of BULK_ORDERS)."""
        result = svc.add_orders(orders)
        if result.added:
            note(request, "Uploaded orders", f"{result.added} added" + (f", {len(result.problems)} refused" if result.problems else ""))
        return result

    @app.put("/orders/{order_id}", tags=["office"])
    def update_order(order_id: Key, o: NewOrder, request: Request) -> Order:
        """Change an order. Before the trucks leave the plan follows by itself; after that, the Plan screen offers a new plan."""
        order = svc.update_order(order_id, o)
        note(request, "Changed an order", f"{order.shop} ({order.id})")
        return order

    @app.delete("/orders/{order_id}", tags=["office"], status_code=204)
    def remove_order(order_id: Key, request: Request) -> None:
        svc.remove_order(order_id)
        note(request, "Removed an order", order_id)

    @app.get("/trucks", tags=["office"])
    def trucks() -> list[TruckView]:
        return svc.trucks_view()

    @app.post("/trucks", tags=["office"], status_code=201)
    def add_truck(t: NewTruck, request: Request) -> Truck:
        truck = svc.add_truck(t)
        note(request, "Added a truck", f"{truck.id}, {truck.type}, {truck.capacity:g} crates, driver {truck.driver}")
        return truck

    @app.put("/trucks/{truck_id}", tags=["office"])
    def update_truck(truck_id: TruckId, body: NewTruck, request: Request) -> Truck:
        """Changes a truck's type, size, driver, depot or spare role. Its name stays."""
        truck = svc.update_truck(truck_id, body)
        note(request, "Changed a truck", f"{truck.id}, {truck.type}, {truck.capacity:g} crates, driver {truck.driver}")
        return truck

    @app.delete("/trucks/{truck_id}", tags=["office"], status_code=204)
    def remove_truck(truck_id: TruckId, request: Request) -> None:
        svc.remove_truck(truck_id)
        note(request, "Removed a truck", truck_id)

    @app.post("/trucks/{truck_id}/driver-code", tags=["office"], status_code=201)
    def new_driver_code(truck_id: TruckId, request: Request) -> DriverCode:
        """A new sign-in code for the truck's driver, shown this once. The phone signed in with the old code is signed out."""
        code = svc.new_driver_code(truck_id)
        note(request, "Made a driver code", truck_id)  # never the code itself
        return code

    @app.delete("/trucks/{truck_id}/driver-code", tags=["office"], status_code=204)
    def remove_driver_code(truck_id: TruckId, request: Request) -> None:
        """The truck's driver can no longer sign in; a phone signed in now is signed out."""
        svc.remove_driver_code(truck_id)
        note(request, "Stopped a driver's sign-in", truck_id)

    @app.post("/trucks/{truck_id}/available", tags=["office"], status_code=204)
    def set_available(truck_id: TruckId, body: Availability, request: Request) -> None:
        svc.set_available(truck_id, body.available)
        note(request, "Switched a truck on" if body.available else "Switched a truck off", truck_id)

    @app.get("/plan", tags=["office"])
    def plan() -> Plan:
        return svc.plan()

    @app.get("/plan/preview", tags=["office"])
    def plan_preview(day: dt.date) -> Plan:
        """A draft plan for a later day from the orders entered for it so far. Not saved and not sent to drivers."""
        return svc.preview(day)

    @app.post("/plan/rebuild", tags=["office"])
    def rebuild(request: Request) -> Plan:
        """Plan the day again with the current orders and trucks. What happened so far is filed in the history first; delivered orders are not planned again."""
        svc.rebuild()
        plan = svc.plan()
        note(request, "Planned the day again", f"{len(plan.routes)} trucks, {sum(len(r.stops) for r in plan.routes)} stops, {len(plan.unplanned)} not planned")
        return plan

    @app.get("/problems", tags=["office"])
    def problems() -> list[Problem]:
        return svc.problems()

    @app.post("/problems/{problem_id}/choose", tags=["office"])
    def choose(problem_id: Key, body: Choice, request: Request) -> Problem:
        problem = svc.choose(problem_id, body)
        chosen = next((o.name for o in problem.options if o.id == problem.chosen_option_id), body.option_id)
        note(request, "Decided a problem", f"{problem.title}: {chosen}")
        return problem

    @app.get("/settings/prices", tags=["office"])
    def get_prices() -> Prices:
        """The office's own costs, if entered. Without all three, no ₹ amounts are shown anywhere."""
        return svc.prices()

    @app.put("/settings/prices", tags=["office"])
    def set_prices(body: Prices, request: Request) -> Prices:
        """Enter or clear the office's costs (leave a field empty to clear it). They steer the planner and show the day in ₹."""
        p = svc.set_prices(body)
        note(request, "Changed the prices", ", ".join(f"{k}: {v:g}" for k, v in p.model_dump(by_alias=True).items() if v is not None) or "cleared")
        return p

    @app.get("/permissions", tags=["office"])
    def permissions() -> list[Permission]:
        """Drivers' requests to load, collect or deliver away from the place, today, newest first."""
        return svc.permissions()

    @app.post("/permissions/{permission_id}/decide", tags=["office"])
    def decide_permission(permission_id: Key, body: PermissionDecision, request: Request) -> Permission:
        """Allow or refuse a driver's request. An allowed request is used once, for that stop."""
        who = getattr(request.state, "who", None)
        p = svc.decide_permission(permission_id, body.allow, (who.name or who.user or "the office") if who else "the office")
        note(request, "Allowed a driver's request" if body.allow else "Refused a driver's request",
             f"Truck {p.truck_id}: {p.action} at {p.place} away from the place. Reason: {p.reason}")
        return p

    @app.get("/summary", tags=["office"])
    def summary() -> DaySummary:
        return svc.summary()

    @app.post("/plan/move", tags=["office"])
    def move_stop(move: StopMove, request: Request) -> Plan:
        """Move one delivery to another truck, or to another place in a truck's order. Refused, with the reason, if a rule would break."""
        plan = svc.move_stop(move)
        note(request, "Moved a delivery", f"Stop {move.stop_id} from {move.from_truck} to {move.to_truck}, place {move.to_position}")
        return plan

    @app.get("/history", tags=["office"])
    def history(limit: Annotated[int, Query(ge=1, le=50)] = 10, before: Annotated[Optional[Key], Query()] = None,
                search: Annotated[Optional[str], Query(max_length=80)] = None, until: Optional[dt.date] = None) -> list[HistoryDay]:
        """Finished days, newest first, `limit` at a time: what was delivered, by whom, signed by whom, and what went wrong.
        The next page: `before` = the last day's id. `until`: start from this date. `search`: only days that mention it."""
        return svc.history(limit, before, search, until)

    @app.get("/history/today", tags=["office"])
    def history_today() -> HistoryDay:
        """Today so far, in the same form as a filed day (its signatures are read with /signatures)."""
        return svc.today_record()

    @app.get("/history/{history_id}/signatures/{truck_id}/{order_id}", tags=["office"])
    def history_signature(history_id: Key, truck_id: TruckId, order_id: Key) -> Signature:
        return svc.history_signature(history_id, truck_id, order_id)

    @app.get("/signatures/{truck_id}/{order_id}", tags=["office"])
    def signature(truck_id: TruckId, order_id: Key) -> Signature:
        """The receiver's signature for one delivery."""
        return svc.signature(truck_id, order_id)

    # ---- driver
    @app.get("/driver/{truck_id}/route", tags=["driver"])
    def driver_route(truck_id: TruckId) -> Route:
        return svc.driver_route(truck_id)

    @app.get("/driver/{truck_id}/doors", tags=["driver"])
    def doors(truck_id: TruckId) -> list[DoorEvent]:
        return svc.door_events(truck_id)

    @app.post("/driver/{truck_id}/loading", tags=["driver"], status_code=204)
    def loading(truck_id: TruckId, body: LoadingRecord) -> None:
        svc.record_loading(truck_id, body, at=phone_time(body.at))

    @app.post("/driver/{truck_id}/deliveries", tags=["driver"], status_code=204)
    def delivery(truck_id: TruckId, body: DeliveryRecord) -> None:
        svc.record_delivery(truck_id, body, at=phone_time(body.at))

    @app.post("/driver/{truck_id}/position", tags=["driver"], status_code=204)
    def position(truck_id: TruckId, body: GpsFix) -> None:
        """The phone's GPS position, sent by the driver app about every 30 seconds while it is open."""
        svc.record_position(truck_id, body)

    @app.post("/driver/{truck_id}/temperature", tags=["driver"])
    def temperature(truck_id: TruckId, body: TemperatureRecord) -> TemperatureResult:
        """A temperature read off the truck's display. Too warm: a cooling problem is raised for the dispatcher."""
        return svc.record_temperature(truck_id, body.temp_c, at=phone_time(body.at))

    @app.post("/driver/{truck_id}/permissions", tags=["driver"], status_code=201)
    def ask_permission(truck_id: TruckId, body: PermissionAsk) -> Permission:
        """The driver asks the office to allow loading, collecting or delivering where the phone does not show them at the place."""
        return svc.ask_permission(truck_id, body)

    @app.post("/driver/{truck_id}/problems", tags=["driver"], status_code=201)
    def report(truck_id: TruckId, body: ProblemReport) -> Problem:
        return svc.report_problem(truck_id, body.kind, body.note, at=phone_time(body.at))

    return app


app = create_app()


def _device(agent: str) -> str:
    """What kind of phone asked, for the office: no more than that is kept."""
    a = agent.lower()
    kind = "Android phone" if "android" in a else "iPhone" if "iphone" in a else "iPad" if "ipad" in a else "Computer" if agent else "Unknown device"
    return kind
