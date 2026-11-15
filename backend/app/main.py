"""HTTP API for the Cold-Chain Console. Run: uvicorn app.main:app --reload  (docs at /docs)."""
import typing
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import catalogue, config, live
from .models import (Availability, Category, CheckItem, CheckResult, Choice, DaySummary, DeliveryRecord, DoorEvent, LoadingRecord, Meta, NewOrder, NewTruck,
                     Option, Order, Plan, Problem, ProblemReport, Product, Route, Truck, Unit)
from .seed import seed
from .service import Conflict, NotFound, Service
from .store import Store


def create_app(store: Store | None = None) -> FastAPI:
    svc = Service(store or Store())

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if config.SEED_DEMO_DATA:
            seed(svc)
        svc.plan()  # builds the plan and fetches road shapes now, so the first visitor does not wait
        yield

    app = FastAPI(title="Cold-Chain Console API", version="2.0", lifespan=lifespan,
                  description="Plans refrigerated deliveries with OR-Tools, tracks freshness with the Arrhenius model and compares recovery options after problems on the road.")
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])
    app.state.service = svc

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, e: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(e)})

    @app.exception_handler(Conflict)
    async def _conflict(_: Request, e: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(e)})

    # ---- reference data
    @app.get("/health", tags=["reference"])
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/meta", tags=["reference"])
    def meta() -> Meta:
        return Meta(units=list(typing.get_args(Unit)), categories=list(typing.get_args(Category)),
                    truck_types=[Option(id=k, label=v) for k, v in catalogue.TRUCK_LABEL.items()],
                    depot_name=f"{config.DEPOT_NAME}, {config.CITY}", date=live.today().isoformat())

    @app.get("/products", tags=["reference"])
    def products() -> list[Product]:
        return svc.products()

    @app.post("/products", tags=["reference"], status_code=201)
    def add_product(p: Product) -> Product:
        if p.storage_min_c > p.storage_max_c:
            raise HTTPException(422, "The lowest storage temperature is above the highest")
        return svc.add_product(p)

    @app.post("/check", tags=["reference"])
    def check(items: list[CheckItem]) -> CheckResult:
        """Which truck each line needs, what it must be kept apart from, and clashes inside one delivery."""
        return svc.check(items)

    # ---- office
    @app.get("/orders", tags=["office"])
    def orders() -> list[Order]:
        return svc.orders()

    @app.post("/orders", tags=["office"], status_code=201)
    def add_order(o: NewOrder) -> Order:
        if o.deliver_from >= o.deliver_until:
            raise HTTPException(422, "Delivery must start before it ends")
        if any(it.storage_min_c > it.storage_max_c for it in o.items):
            raise HTTPException(422, "An item's lowest storage temperature is above its highest")
        return svc.add_order(o)

    @app.delete("/orders/{order_id}", tags=["office"], status_code=204)
    def remove_order(order_id: str) -> None:
        svc.remove_order(order_id)

    @app.get("/trucks", tags=["office"])
    def trucks() -> list[Truck]:
        return svc.trucks()

    @app.post("/trucks", tags=["office"], status_code=201)
    def add_truck(t: NewTruck) -> Truck:
        return svc.add_truck(t)

    @app.post("/trucks/{truck_id}/available", tags=["office"], status_code=204)
    def set_available(truck_id: str, body: Availability) -> None:
        svc.set_available(truck_id, body.available)

    @app.get("/plan", tags=["office"])
    def plan() -> Plan:
        return svc.plan()

    @app.post("/plan/rebuild", tags=["office"])
    def rebuild() -> Plan:
        """Plan the day again with the current orders and trucks. Deliveries and problems recorded today are cleared."""
        svc.rebuild()
        return svc.plan()

    @app.get("/problems", tags=["office"])
    def problems() -> list[Problem]:
        return svc.problems()

    @app.post("/problems/{problem_id}/choose", tags=["office"])
    def choose(problem_id: str, body: Choice) -> Problem:
        return svc.choose(problem_id, body)

    @app.get("/summary", tags=["office"])
    def summary() -> DaySummary:
        return svc.summary()

    # ---- driver
    @app.get("/driver/{truck_id}/route", tags=["driver"])
    def driver_route(truck_id: str) -> Route:
        return svc.driver_route(truck_id)

    @app.get("/driver/{truck_id}/doors", tags=["driver"])
    def doors(truck_id: str) -> list[DoorEvent]:
        return svc.door_events(truck_id)

    @app.post("/driver/{truck_id}/loading", tags=["driver"], status_code=204)
    def loading(truck_id: str, body: LoadingRecord) -> None:
        svc.record_loading(truck_id, body)

    @app.post("/driver/{truck_id}/deliveries", tags=["driver"], status_code=204)
    def delivery(truck_id: str, body: DeliveryRecord) -> None:
        svc.record_delivery(truck_id, body)

    @app.post("/driver/{truck_id}/problems", tags=["driver"], status_code=201)
    def report(truck_id: str, body: ProblemReport) -> Problem:
        return svc.report_problem(truck_id, body.kind, body.note)

    return app


app = create_app()
