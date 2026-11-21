"""HTTP API for the Cold-Chain Console. Run: uvicorn app.main:app --reload  (docs at /docs while developing)."""
import json
import logging
import re
import time
import typing
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import Field

from . import ai, auth, catalogue, config, live, observability
from .models import (Availability, BulkResult, GpsFix, StopMove, HistoryDay, OrderView, Category, CheckItem, CheckResult, Choice, DaySummary, DeliveryRecord, DoorEvent, LoadingRecord, Login, DriverCode, DriverLogin, Meta, NewOrder, NewTruck,
                     Key, Option, Order, Plan, Problem, ProblemReport, Product, Route, Session, Signature, TemperatureRecord, TraitsQuestion, TraitsSuggestion, TemperatureResult, Truck, TruckId, TruckView, Unit)
from .service import Conflict, NotFound, Service, phone_time
from .store import Store

log = logging.getLogger("coldchain.api")
ONCE_KEY = re.compile(r"[A-Za-z0-9-]{8,64}")

FIELD_NAMES = {"capacity": "How many crates it holds", "id": "Truck name", "driver": "Driver's name", "shop": "Deliver to", "drop": "Drop location",
               "pickup": "Pick-up location", "quantity": "Quantity", "halfLifeHours": "Freshness halves after", "storageMinC": "Keep at least",
               "storageMaxC": "Keep at most", "deliverFrom": "Deliver from", "deliverUntil": "Deliver until", "packedOn": "Packed on", "product": "Product name",
               "name": "Product name", "receivedBy": "Received by", "tempC": "Temperature", "lat": "Latitude", "lng": "Longitude", "note": "Note", "password": "Password", "items": "Products"}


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

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": _plain(e.errors())})

    # ---- signing in
    @app.get("/auth/session", tags=["access"])
    def session(request: Request) -> Session:
        signed = auth.who(request, svc.store)
        return Session(signed_in=signed is not None, required=auth.required(), role=signed and signed.role, truck_id=(signed.truck or None) if signed else None)

    @app.post("/auth/login", tags=["access"], status_code=204)
    def login(body: Login, request: Request, response: Response) -> None:
        auth.limit(svc.store, request, "login")
        if not auth.password_matches(body.password):
            raise HTTPException(401, "That password is not right.")
        auth.set_cookie(response)

    @app.post("/auth/driver-login", tags=["access"], status_code=204)
    def driver_login(body: DriverLogin, request: Request, response: Response) -> None:
        """A driver signs in with their truck's number and the code from the office; the phone then sees only that truck."""
        auth.limit(svc.store, request, "login")
        signed = svc.driver_sign_in(body.truck_id, body.code)
        if not signed:
            raise HTTPException(401, "That truck number and code do not match. Check them with the office.")
        auth.set_cookie(response, signed)

    @app.post("/auth/logout", tags=["access"], status_code=204)
    def logout(response: Response) -> None:
        auth.clear_cookie(response)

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
    def add_product(p: Product) -> Product:
        return svc.add_product(p)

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
    def add_order(o: NewOrder) -> Order:
        return svc.add_order(o)

    @app.post("/orders/bulk", tags=["office"])
    def add_orders(orders: Annotated[list[NewOrder], Field(min_length=1, max_length=config.BULK_ORDERS)]) -> BulkResult:
        """Several orders at once, from an uploaded list (sent in groups of BULK_ORDERS)."""
        return svc.add_orders(orders)

    @app.put("/orders/{order_id}", tags=["office"])
    def update_order(order_id: Key, o: NewOrder) -> Order:
        """Change an order. Before the trucks leave the plan follows by itself; after that, the Plan screen offers a new plan."""
        return svc.update_order(order_id, o)

    @app.delete("/orders/{order_id}", tags=["office"], status_code=204)
    def remove_order(order_id: Key) -> None:
        svc.remove_order(order_id)

    @app.get("/trucks", tags=["office"])
    def trucks() -> list[TruckView]:
        return svc.trucks_view()

    @app.post("/trucks", tags=["office"], status_code=201)
    def add_truck(t: NewTruck) -> Truck:
        return svc.add_truck(t)

    @app.put("/trucks/{truck_id}", tags=["office"])
    def update_truck(truck_id: TruckId, body: NewTruck) -> Truck:
        """Changes a truck's type, size, driver, depot or spare role. Its name stays."""
        return svc.update_truck(truck_id, body)

    @app.delete("/trucks/{truck_id}", tags=["office"], status_code=204)
    def remove_truck(truck_id: TruckId) -> None:
        svc.remove_truck(truck_id)

    @app.post("/trucks/{truck_id}/driver-code", tags=["office"], status_code=201)
    def new_driver_code(truck_id: TruckId) -> DriverCode:
        """A new sign-in code for the truck's driver, shown this once. The phone signed in with the old code is signed out."""
        return svc.new_driver_code(truck_id)

    @app.delete("/trucks/{truck_id}/driver-code", tags=["office"], status_code=204)
    def remove_driver_code(truck_id: TruckId) -> None:
        """The truck's driver can no longer sign in; a phone signed in now is signed out."""
        svc.remove_driver_code(truck_id)

    @app.post("/trucks/{truck_id}/available", tags=["office"], status_code=204)
    def set_available(truck_id: TruckId, body: Availability) -> None:
        svc.set_available(truck_id, body.available)

    @app.get("/plan", tags=["office"])
    def plan() -> Plan:
        return svc.plan()

    @app.post("/plan/rebuild", tags=["office"])
    def rebuild() -> Plan:
        """Plan the day again with the current orders and trucks. What happened so far is filed in the history first; delivered orders are not planned again."""
        svc.rebuild()
        return svc.plan()

    @app.get("/problems", tags=["office"])
    def problems() -> list[Problem]:
        return svc.problems()

    @app.post("/problems/{problem_id}/choose", tags=["office"])
    def choose(problem_id: Key, body: Choice) -> Problem:
        return svc.choose(problem_id, body)

    @app.get("/summary", tags=["office"])
    def summary() -> DaySummary:
        return svc.summary()

    @app.post("/plan/move", tags=["office"])
    def move_stop(move: StopMove) -> Plan:
        """Move one delivery to another truck, or to another place in a truck's order. Refused, with the reason, if a rule would break."""
        return svc.move_stop(move)

    @app.get("/history", tags=["office"])
    def history() -> list[HistoryDay]:
        """Finished days, newest first: what was delivered, by whom, signed by whom, and what went wrong."""
        return svc.history()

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

    @app.post("/driver/{truck_id}/problems", tags=["driver"], status_code=201)
    def report(truck_id: TruckId, body: ProblemReport) -> Problem:
        return svc.report_problem(truck_id, body.kind, body.note, at=phone_time(body.at))

    return app


app = create_app()
