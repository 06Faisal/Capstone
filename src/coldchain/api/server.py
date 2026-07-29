"""FastAPI backend for the cold-chain optimization demo.

Every endpoint runs the real pipeline -- there are no canned results. `/optimize`
builds a QUBO and anneals it, `/disrupt` re-simulates the committed plan under new
conditions, and `/replan` re-solves the unfinished tail warm-started from the plan
already on the road.

State is a per-session dictionary held in memory. A capstone demo has one operator
and one scenario at a time; a persistent store would add deployment surface without
changing anything a reviewer sees.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..config import PRODUCTS
from ..data.disruption import NONE, Disruption, random_disruption
from ..data.instance import Instance, Route, Solution
from ..data.solomon import generate, instance_class
from ..data.weather import describe, fetch_profile, synthetic_profile
from ..evaluate.metrics import Evaluation, compare, simulate
from ..control.monitor import Thresholds, assess
from ..optimize.baseline import solve_baseline
from ..optimize.qubo import build, variable_report
from ..optimize.solve import reoptimize, solve
from ..predict.urgency import remaining_shelf_life_h, urgency_scores

WEB_DIR = Path(__file__).resolve().parents[3] / "web"

app = FastAPI(title="Cold-Chain QUBO Optimizer", version="1.0")

SESSIONS: dict[str, dict] = {}


# --------------------------------------------------------------------------- #
# request models
# --------------------------------------------------------------------------- #

class ScenarioRequest(BaseModel):
    """A shift as a depot manager would describe it, not as a benchmark names it."""

    orders: int = Field(12, ge=4, le=40)
    trucks: int = Field(3, ge=1, le=6)
    pallets_per_truck: float = Field(200.0, ge=40.0, le=600.0)
    shift_start: float = Field(6.0, ge=0.0, le=22.0)
    """Wall-clock hour vehicles leave the depot."""
    shift_hours: float = Field(10.0, ge=4.0, le=16.0)
    service_area: str = "R"
    """R spread out, C dense clusters, RC a city with outlying stops."""
    product_mix: str = "mixed"
    city: str = "dubai"
    use_live_weather: bool = True
    forecast_high_c: float = Field(37.0, ge=-10.0, le=55.0)
    """Used when live weather is off or unreachable."""
    order_book: int = Field(1, ge=0, le=999)
    """Which day's orders to load. Same number reproduces the same shift exactly."""


class OptimizeRequest(BaseModel):
    session: str
    solver: str = "qubo"
    """qubo | ortools-cost | ortools-spoilage"""
    policy: str = "balanced"
    """cost | balanced | freshness -- how hard to trade distance for freshness."""
    effort: str = "balanced"
    """quick | balanced | thorough -- how long the optimizer may search."""


class DisruptRequest(BaseModel):
    session: str
    kind: str = "traffic"
    seed: int = 5


class ReplanRequest(BaseModel):
    session: str
    completed_fraction: float = Field(0.25, ge=0.0, le=0.9)


# Operator-facing settings map to solver parameters in one place, so the UI never
# has to know what a "sweep" is and the mapping can be tuned without touching it.
POLICY_WEIGHT = {"cost": 0.0, "balanced": 1.0, "freshness": 2.5}
EFFORT_BUDGET = {
    "quick": {"reads": 40, "sweeps": 800, "rounds": 1, "time_limit_s": 2},
    "balanced": {"reads": 100, "sweeps": 1800, "rounds": 2, "time_limit_s": 5},
    "thorough": {"reads": 250, "sweeps": 4000, "rounds": 3, "time_limit_s": 12},
}

CITIES = {
    "dubai": (25.2048, 55.2708),
    "karachi": (24.8607, 67.0011),
    "nairobi": (-1.2921, 36.8219),
    "sao_paulo": (-23.5505, -46.6333),
    "rotterdam": (51.9244, 4.4777),
}
"""Depot locations. The set spans hot and temperate climates on purpose -- ambient
temperature is an input to the spoilage model, so the same order book behaves very
differently in Nairobi and Rotterdam."""


# --------------------------------------------------------------------------- #
# serialisation
# --------------------------------------------------------------------------- #

def _session(sid: str) -> dict:
    if sid not in SESSIONS:
        raise HTTPException(404, "unknown session -- create a scenario first")
    return SESSIONS[sid]


def instance_payload(inst: Instance) -> dict:
    urg = urgency_scores(inst)
    dlat, dlon = inst.latlon(0)
    return {
        "name": inst.name,
        "class": instance_class(inst.name),
        "vehicles": inst.vehicles,
        "capacity": inst.capacity,
        "horizon": inst.horizon,
        "dispatch_hour": inst.dispatch_hour,
        "total_pallets": round(sum(c.demand for c in inst.customers), 1),
        "cargo_value": round(
            sum(c.demand * PRODUCTS[c.product].unit_value for c in inst.customers), 2
        ),
        "depot": {"lat": dlat, "lon": dlon, "x": inst.depot[0], "y": inst.depot[1]},
        "customers": [
            {
                "id": c.id,
                "lat": inst.latlon(i + 1)[0],
                "lon": inst.latlon(i + 1)[1],
                "x": c.x,
                "y": c.y,
                "demand": c.demand,
                "product": c.product,
                "ready": round(c.ready, 2),
                "due": round(c.due, 2),
                "service": round(c.service, 3),
                "priority": c.priority,
                "urgency": round(urg[c.id], 3),
                "shelf_life_left_h": round(remaining_shelf_life_h(c), 1),
                "setpoint": PRODUCTS[c.product].setpoint,
                "band": list(PRODUCTS[c.product].band),
                "value": round(c.demand * PRODUCTS[c.product].unit_value, 2),
            }
            for i, c in enumerate(inst.customers)
        ],
    }


def plan_payload(inst: Instance, sol: Solution, ev: Evaluation) -> dict:
    """Routes as map polylines plus per-stop outcomes for the dashboard."""
    idx_of = {c.id: i + 1 for i, c in enumerate(inst.customers)}
    stops_by_route = {r.vehicle: {s.customer: s for s in r.stops} for r in ev.routes}

    routes = []
    for r in sol.routes:
        if not r.stops:
            continue
        path = [inst.latlon(0)] + [inst.latlon(idx_of[c]) for c in r.stops] + [inst.latlon(0)]
        detail = stops_by_route.get(r.vehicle, {})
        rr = next((x for x in ev.routes if x.vehicle == r.vehicle), None)
        routes.append(
            {
                "vehicle": r.vehicle,
                "stops": r.stops,
                "path": [{"lat": la, "lon": lo} for la, lo in path],
                "load": round(rr.load, 1) if rr else 0.0,
                "distance": round(rr.distance, 1) if rr else 0.0,
                "finish_h": round(rr.finish_h, 2) if rr else 0.0,
                "setpoint_c": rr.setpoint_c if rr else None,
                "thermal_conflict": rr.thermal_conflict if rr else False,
                "detail": [
                    {
                        "customer": cid,
                        "arrival_h": detail[cid].arrival_h if cid in detail else None,
                        "late_h": detail[cid].late_h if cid in detail else None,
                        "quality": detail[cid].quality if cid in detail else 0.0,
                        "temp_c": detail[cid].temp_c if cid in detail else None,
                        "spoil_value": detail[cid].spoil_value if cid in detail else None,
                    }
                    for cid in r.stops
                ],
            }
        )

    return {
        "solver": sol.solver,
        "routes": routes,
        "metrics": ev.summary(),
        "violations": ev.violations,
        "repaired": sol.repaired,
        "unserved": ev.unserved,
    }


# --------------------------------------------------------------------------- #
# endpoints
# --------------------------------------------------------------------------- #

@app.post("/api/scenario")
def create_scenario(req: ScenarioRequest) -> dict:
    """Load a shift: orders, fleet, depot location, and today's weather."""
    lat, lon = CITIES.get(req.city, CITIES["dubai"])

    if req.use_live_weather:
        profile, source = fetch_profile(lat, lon)
    else:
        profile, source = synthetic_profile(req.forecast_high_c), "manual forecast"

    inst = generate(
        n=req.orders,
        kind=req.service_area,
        vehicles=req.trucks,
        capacity=req.pallets_per_truck,
        seed=req.order_book,
        day_hours=req.shift_hours,
        product_mix=req.product_mix,
        dispatch_hour=req.shift_start,
        ambient=profile,
    )
    inst.lat0, inst.lon0 = lat, lon

    sid = uuid.uuid4().hex[:12]
    SESSIONS[sid] = {
        "instance": inst,
        "plan": None,
        "dispatched": None,
        "disruption": NONE,
        "assessment": None,
        "history": [],
    }

    qb = build(inst)
    return {
        "session": sid,
        "instance": instance_payload(inst),
        "model": variable_report(qb),
        "weather": {
            **describe(profile),
            "source": source,
            "city": req.city,
            "shift": f"{int(req.shift_start):02d}:00–{int(req.shift_start + req.shift_hours) % 24:02d}:00",
            "ambient_at_dispatch": round(profile[int(req.shift_start) % 24], 1),
            "hourly": [round(t, 1) for t in profile],
        },
    }


@app.post("/api/optimize")
def optimize(req: OptimizeRequest) -> dict:
    """Run the selected solver and commit the result as the session's plan."""
    state = _session(req.session)
    inst: Instance = state["instance"]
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
        extra = {
            "variables": stats.variables,
            "feasible_read_pct": round(100 * stats.feasible_rate, 1),
            "best_energy": round(stats.best_energy, 2),
            "anneal_s": round(stats.anneal_s, 3),
            "build_s": round(stats.build_s, 3),
            "model": variable_report(qb),
        }
    elif req.solver in ("ortools-cost", "ortools-spoilage"):
        sol = solve_baseline(
            inst, variant=req.solver.split("-", 1)[1], time_limit_s=budget["time_limit_s"]
        )
        extra = {}
    else:
        raise HTTPException(400, f"unknown solver {req.solver!r}")

    ev = simulate(inst, sol)
    state["plan"] = sol
    state["dispatched"] = ev
    state["disruption"] = NONE
    state["history"].append({"stage": "plan", "metrics": ev.summary()})

    return {
        "plan": plan_payload(inst, sol, ev),
        "solver_detail": extra,
        "wall_s": round(time.perf_counter() - t0, 3),
    }


@app.post("/api/compare")
def compare_solvers(req: OptimizeRequest) -> dict:
    """Run all three solvers on the same instance -- the benchmark, live.

    This is the endpoint that backs the project's central claim, so it deliberately
    scores every solver with the same simulation rather than each solver's own
    objective.
    """
    state = _session(req.session)
    inst: Instance = state["instance"]
    c_spoil = POLICY_WEIGHT.get(req.policy, 1.0)
    budget = EFFORT_BUDGET.get(req.effort, EFFORT_BUDGET["balanced"])

    results = []
    for name in ("ortools-cost", "ortools-spoilage", "qubo"):
        if name == "qubo":
            sol, stats, _ = solve(
                inst,
                c_spoil=c_spoil,
                reads=budget["reads"],
                sweeps=budget["sweeps"],
                rounds=budget["rounds"],
            )
        else:
            sol = solve_baseline(
                inst, variant=name.split("-", 1)[1], time_limit_s=budget["time_limit_s"]
            )
        ev = simulate(inst, sol)
        results.append({"name": name, **ev.summary()})

    return {"results": results}


@app.post("/api/disrupt")
def disrupt(req: DisruptRequest) -> dict:
    """Apply a disruption and re-score the committed plan under it."""
    state = _session(req.session)
    inst: Instance = state["instance"]
    sol: Solution | None = state["plan"]
    if sol is None:
        raise HTTPException(400, "optimize before disrupting")

    dis = random_disruption(inst, seed=req.seed, kind=req.kind)
    state["disruption"] = dis

    before = simulate(inst, sol)
    after = simulate(inst, sol, dis)
    state["history"].append({"stage": "disrupted", "metrics": after.summary()})

    zone = None
    if dis.zone_center:
        # project the disruption zone onto the map so the operator can see it
        cx, cy = dis.zone_center
        tmp = Instance(
            name="zone",
            depot=(cx, cy),
            customers=[],
            vehicles=1,
            capacity=1,
            horizon=1,
            speed=inst.speed,
            lat0=inst.lat0,
            lon0=inst.lon0,
        )
        lat, lon = tmp.latlon(0)
        zone = {"lat": lat, "lon": lon, "radius_m": dis.zone_radius * 400}

    verdict = assess(inst, sol, dis, dispatched=state.get("dispatched") or before)
    state["assessment"] = verdict

    return {
        "disruption": {**dis.to_dict(), "zone_map": zone},
        "impact": {
            "before": before.summary(),
            "after": after.summary(),
            "delta": compare(before, after),
        },
        "assessment": verdict.summary(),
        "plan": plan_payload(inst, sol, after),
    }


@app.post("/api/replan")
def replan(req: ReplanRequest) -> dict:
    """Re-optimize the unfinished tail under the active disruption, warm-started."""
    state = _session(req.session)
    inst: Instance = state["instance"]
    sol: Solution | None = state["plan"]
    dis: Disruption = state["disruption"]
    if sol is None:
        raise HTTPException(400, "optimize before replanning")
    if not dis.active:
        raise HTTPException(400, "no active disruption to respond to")

    # Vehicles are assumed to be part-way through their routes when the disruption
    # lands; those stops are done and cannot be re-planned.
    completed: set[int] = set()
    for r in sol.routes:
        take = int(len(r.stops) * req.completed_fraction)
        completed.update(r.stops[:take])

    t0 = time.perf_counter()
    new_sol, stats = reoptimize(inst, sol, dis, completed=completed)
    wall = time.perf_counter() - t0

    before = simulate(inst, sol, dis)
    after = simulate(inst, new_sol, dis)
    state["plan"] = new_sol
    state["history"].append({"stage": "replanned", "metrics": after.summary()})

    return {
        "plan": plan_payload(inst, new_sol, after),
        "completed": sorted(completed),
        "committed": not new_sol.solver.endswith("kept"),
        "impact": {
            "before": before.summary(),
            "after": after.summary(),
            "delta": compare(before, after),
        },
        "solver_detail": {
            "warm_started": stats.warm_started,
            "variables": stats.variables,
            "anneal_s": round(stats.anneal_s, 3),
            "wall_s": round(wall, 3),
        },
    }


@app.post("/api/monitor")
def monitor(req: DisruptRequest) -> dict:
    """Ask whether the plan on the road still deserves to be followed.

    Separate from /api/disrupt so it can be polled on a timer as conditions drift,
    which is what a live deployment would do with position updates arriving from
    drivers' phones.
    """
    state = _session(req.session)
    inst: Instance = state["instance"]
    sol: Solution | None = state["plan"]
    if sol is None:
        raise HTTPException(400, "no plan to monitor")

    verdict = assess(
        inst, sol, state["disruption"], dispatched=state.get("dispatched")
    )
    state["assessment"] = verdict
    return verdict.summary()


@app.get("/api/session/{sid}")
def session_state(sid: str) -> dict:
    state = _session(sid)
    inst: Instance = state["instance"]
    sol: Solution | None = state["plan"]
    return {
        "instance": instance_payload(inst),
        "history": state["history"],
        "disruption": state["disruption"].to_dict(),
        "plan": plan_payload(inst, sol, simulate(inst, sol, state["disruption"]))
        if sol
        else None,
    }


@app.get("/api/health")
def health() -> dict:
    from ..optimize.baseline import HAVE_ORTOOLS

    return {"ok": True, "ortools": HAVE_ORTOOLS, "sessions": len(SESSIONS)}


from .planner import router as planner_router  # noqa: E402  (avoids a circular import)

app.include_router(planner_router)


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")
