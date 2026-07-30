"""Endpoints for shifts an operator types in, rather than generated benchmarks.

`server.py` runs generated instances for measurement. These routes run the real
order book: this depot, this fleet, these destinations, these quantities. Same
solver, same simulation, same metrics -- only the input differs, which is the point.
Anything that works here is what the benchmark was measuring.
"""

from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..config import PRODUCTS
from ..control.monitor import assess
from ..data.disruption import NONE, random_disruption
from ..data.instance import Instance, Solution
from ..data.scenario import (
    Destination,
    OrderLine,
    build_instance,
    catalogue,
    compatibility_matrix,
    register_products,
)
from ..data.geocode import geocode
from ..data.weather import describe, fetch_profile, synthetic_profile
from ..evaluate.metrics import Evaluation, simulate
from ..optimize.baseline import solve_baseline
from ..optimize.qubo import build, variable_report
from ..optimize.solve import reoptimize, solve
from ..predict.urgency import urgency_scores

router = APIRouter()


# --------------------------------------------------------------------------- #
# request models
# --------------------------------------------------------------------------- #

class OrderLineIn(BaseModel):
    product: str
    quantity: float = Field(..., gt=0, le=2000)
    priority: float = Field(0.5, ge=0.0, le=1.0)
    age_at_load_h: float = Field(0.0, ge=0.0, le=400.0)


class DestinationIn(BaseModel):
    id: str
    name: str
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    lines: list[OrderLineIn] = []
    window_open: float | None = None
    window_close: float | None = None


class CustomProductIn(BaseModel):
    """A product the built-in catalogue does not know about.

    Every field is required physics. The spoilage model cannot guess how fast an
    unfamiliar fruit decays, so an operator adding one has to say.
    """

    key: str
    temp_min: float
    temp_max: float
    setpoint: float
    shelf_life_h: float = Field(..., gt=0)
    unit_value: float = Field(..., ge=0)
    k_ref: float = Field(0.03, gt=0)
    t_ref: float = 4.0
    q10: float = Field(3.0, gt=1.0)


class PlanRequest(BaseModel):
    depot_lat: float = Field(..., ge=-90, le=90)
    depot_lon: float = Field(..., ge=-180, le=180)
    depot_name: str = "Depot"
    destinations: list[DestinationIn]
    trucks: int = Field(3, ge=1, le=10)
    pallets_per_truck: float = Field(200.0, gt=0, le=2000)
    shift_start: float = Field(6.0, ge=0.0, le=23.0)
    shift_hours: float = Field(10.0, ge=2.0, le=16.0)
    speed_kmh: float = Field(34.0, gt=5.0, le=120.0)
    policy: str = "balanced"
    effort: str = "balanced"
    solver: str = "qubo"
    use_live_weather: bool = True
    forecast_high_c: float = 34.0
    custom_products: list[CustomProductIn] = []


class EventRequest(BaseModel):
    kind: str = "traffic"
    seed: int = 5


# --------------------------------------------------------------------------- #
# serialisation
# --------------------------------------------------------------------------- #

def truck_payload(inst: Instance, sol: Solution, ev: Evaluation) -> list[dict]:
    """One entry per truck: what it carries, at what temperature, in what order.

    The interface is organised around trucks rather than stops because the carriage
    temperature is a property of the truck, and it is the decision an operator most
    needs to see: which products ended up sharing a compartment, and at what setting.
    """
    by_id = {c.id: c for c in inst.customers}
    idx_of = {c.id: i + 1 for i, c in enumerate(inst.customers)}
    urgency = urgency_scores(inst)
    trucks = []

    for r in sol.routes:
        rr = next((x for x in ev.routes if x.vehicle == r.vehicle), None)
        detail = {s.customer: s for s in (rr.stops if rr else [])}

        if not r.stops:
            trucks.append({"truck": r.vehicle + 1, "empty": True, "stops": [], "products": []})
            continue

        loaded: dict[str, float] = {}
        for cid in r.stops:
            loaded[by_id[cid].product] = loaded.get(by_id[cid].product, 0.0) + by_id[cid].demand

        trucks.append(
            {
                "truck": r.vehicle + 1,
                "empty": False,
                "setpoint_c": rr.setpoint_c if rr else None,
                "thermal_conflict": rr.thermal_conflict if rr else False,
                "load": round(rr.load, 1) if rr else 0.0,
                "capacity": inst.capacity,
                "distance_km": round(rr.distance, 1) if rr else 0.0,
                "returns_h": round(rr.finish_h, 2) if rr else 0.0,
                "products": [
                    {"key": k, "quantity": round(v, 1), "band": list(PRODUCTS[k].band)}
                    for k, v in sorted(loaded.items(), key=lambda kv: -kv[1])
                ],
                "path": [
                    {"lat": la, "lon": lo}
                    for la, lo in [inst.latlon(0)]
                    + [inst.latlon(idx_of[c]) for c in r.stops]
                    + [inst.latlon(0)]
                ],
                "stops": [
                    {
                        "line_id": cid,
                        "destination": by_id[cid].dest_name,
                        "dest_id": by_id[cid].dest_id,
                        "product": by_id[cid].product,
                        "quantity": by_id[cid].demand,
                        "lat": inst.latlon(idx_of[cid])[0],
                        "lon": inst.latlon(idx_of[cid])[1],
                        "window": [by_id[cid].ready, by_id[cid].due],
                        "urgency": round(urgency[cid], 3),
                        "arrival_h": detail[cid].arrival_h if cid in detail else None,
                        "late_h": detail[cid].late_h if cid in detail else None,
                        "quality": detail[cid].quality if cid in detail else 0.0,
                        "temp_c": detail[cid].temp_c if cid in detail else None,
                        "spoil_value": detail[cid].spoil_value if cid in detail else None,
                        "deadline_h": detail[cid].deadline_h if cid in detail else None,
                    }
                    for cid in r.stops
                ],
            }
        )
    return trucks


# --------------------------------------------------------------------------- #
# endpoints
# --------------------------------------------------------------------------- #

@router.get("/api/catalogue")
def get_catalogue() -> dict:
    """Products the depot can carry, with the temperature bands that constrain them."""
    return {"products": catalogue(), "compatible": compatibility_matrix()}


@router.get("/api/geocode")
def geocode_city(q: str) -> dict:
    """Resolve a city name the frontend's bundled list doesn't cover."""
    result, source = geocode(q)
    if result is None:
        raise HTTPException(404, f"could not locate {q!r}")
    return {**result, "source": source}


@router.post("/api/plan")
def plan_shift(req: PlanRequest) -> dict:
    """Plan a shift from an operator's own order book."""
    from .server import EFFORT_BUDGET, POLICY_WEIGHT, SESSIONS

    if req.custom_products:
        register_products([p.model_dump() for p in req.custom_products])

    known = set(PRODUCTS)
    for d in req.destinations:
        for ln in d.lines:
            if ln.product not in known:
                raise HTTPException(400, f"unknown product {ln.product!r}")

    dests = [
        Destination(
            id=d.id,
            name=d.name,
            lat=d.lat,
            lon=d.lon,
            window_open=d.window_open,
            window_close=d.window_close,
            lines=[
                OrderLine(
                    product=ln.product,
                    quantity=ln.quantity,
                    priority=ln.priority,
                    age_at_load_h=ln.age_at_load_h,
                )
                for ln in d.lines
            ],
        )
        for d in req.destinations
    ]
    if not any(d.lines for d in dests):
        raise HTTPException(400, "add at least one order line before planning")

    if req.use_live_weather:
        profile, source = fetch_profile(req.depot_lat, req.depot_lon)
    else:
        profile, source = synthetic_profile(req.forecast_high_c), "manual forecast"

    inst = build_instance(
        depot=(req.depot_lat, req.depot_lon),
        destinations=dests,
        trucks=req.trucks,
        pallets_per_truck=req.pallets_per_truck,
        shift_start=req.shift_start,
        shift_hours=req.shift_hours,
        speed_kmh=req.speed_kmh,
        ambient=profile,
        name=f"{req.depot_name} shift",
    )

    c_spoil = POLICY_WEIGHT.get(req.policy, 1.0)
    budget = EFFORT_BUDGET.get(req.effort, EFFORT_BUDGET["balanced"])

    t0 = time.perf_counter()
    if req.solver == "qubo":
        sol, stats, qb = solve(
            inst,
            c_spoil=c_spoil,
            reads=budget["reads"],
            sweeps=budget["sweeps"],
            rounds=budget["rounds"],
        )
        model = {
            **variable_report(qb),
            "feasible_read_pct": round(100 * stats.feasible_rate, 1),
            "anneal_s": round(stats.anneal_s, 3),
        }
    elif req.solver in ("ortools-cost", "ortools-spoilage"):
        sol = solve_baseline(
            inst, variant=req.solver.split("-", 1)[1], time_limit_s=budget["time_limit_s"]
        )
        model = {}
    else:
        raise HTTPException(400, f"unknown solver {req.solver!r}")

    ev = simulate(inst, sol)

    sid = uuid.uuid4().hex[:12]
    SESSIONS[sid] = {
        "instance": inst,
        "plan": sol,
        "dispatched": ev,
        "disruption": NONE,
        "assessment": None,
        "history": [{"stage": "plan", "metrics": ev.summary()}],
    }

    dlat, dlon = inst.latlon(0)
    return {
        "session": sid,
        "depot": {"name": req.depot_name, "lat": dlat, "lon": dlon},
        "trucks": truck_payload(inst, sol, ev),
        "metrics": ev.summary(),
        "violations": ev.violations,
        "model": model,
        "weather": {
            **describe(profile),
            "source": source,
            "hourly": [round(t, 1) for t in profile],
        },
        "shift": {
            "start": req.shift_start,
            "hours": req.shift_hours,
            "lines": inst.n,
            "pallets": round(sum(c.demand for c in inst.customers), 1),
            "cargo_value": round(
                sum(c.demand * PRODUCTS[c.product].unit_value for c in inst.customers), 2
            ),
        },
        "wall_s": round(time.perf_counter() - t0, 3),
    }


@router.post("/api/plan/{sid}/event")
def plan_event(sid: str, req: EventRequest) -> dict:
    """Report something going wrong, then re-plan what has not been delivered."""
    from .server import SESSIONS

    if sid not in SESSIONS:
        raise HTTPException(404, "unknown shift -- plan one first")
    state = SESSIONS[sid]
    inst: Instance = state["instance"]
    sol: Solution = state["plan"]

    before = state["dispatched"] or simulate(inst, sol)
    # Land the event while trucks are still out. A short round finishing in two
    # hours cannot be disrupted by something that happens in hour four.
    span = max((r.finish_h for r in before.routes if r.stops), default=inst.horizon)
    dis = random_disruption(inst, seed=req.seed, kind=req.kind, span_h=span)
    state["disruption"] = dis
    held = simulate(inst, sol, dis)
    verdict = assess(inst, sol, dis, dispatched=before)

    # the first drop of each truck is assumed already made when the event lands
    completed = {r.stops[0] for r in sol.routes if r.stops}
    new_sol, stats = reoptimize(inst, sol, dis, completed=completed)
    fixed = simulate(inst, new_sol, dis)
    state["plan"] = new_sol

    return {
        "event": dis.to_dict(),
        "assessment": verdict.summary(),
        "held": held.summary(),
        "replanned": fixed.summary(),
        "committed": not new_sol.solver.endswith("kept"),
        "trucks": truck_payload(inst, new_sol, fixed),
        "replan_s": round(stats.anneal_s, 3),
    }
