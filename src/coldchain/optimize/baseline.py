"""Classical VRPTW baselines, for an honest comparison.

Two variants, and the second one is the important one:

- `cost` -- standard distance-minimising VRPTW. This is what the cold-chain
  literature's classical heuristics optimise and what a dispatcher does today.
- `spoilage` -- the same solver with an urgency-weighted lateness penalty, so
  perishable loads are pulled earlier.

Without the second variant the benchmark could not separate *"QUBO helped"* from
*"caring about spoilage helped"*. Any honest claim about the QUBO formulation has to
beat a classical solver that also knows about spoilage, not just one that ignores it.

Times are passed to OR-Tools in integer seconds because its dimensions are integral;
converting at the boundary keeps rounding out of the model.
"""

from __future__ import annotations

import time

from ..data.instance import Instance, Route, Solution
from ..predict.decay import compatible_load, thermally_forbidden
from ..predict.urgency import urgency_scores

try:  # pragma: no cover - exercised by absence, not by tests
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    HAVE_ORTOOLS = True
except ImportError:  # pragma: no cover
    HAVE_ORTOOLS = False

SCALE = 100
"""Distance units -> integer solver units."""

TIME_SCALE = 3600
"""Hours -> integer seconds."""


def solve_baseline(
    instance: Instance,
    variant: str = "cost",
    time_limit_s: int = 5,
) -> Solution:
    """Solve with OR-Tools, or fall back to a nearest-neighbour heuristic."""
    if not HAVE_ORTOOLS:
        return nearest_neighbour(instance, variant=variant)

    t0 = time.perf_counter()
    n = instance.n
    depot = 0
    size = n + 1

    manager = pywrapcp.RoutingIndexManager(size, instance.vehicles, depot)
    routing = pywrapcp.RoutingModel(manager)

    d = instance.dist

    def distance_cb(i, j):
        return int(round(float(d[manager.IndexToNode(i), manager.IndexToNode(j)]) * SCALE))

    transit = routing.RegisterTransitCallback(distance_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(transit)

    # --- capacity ------------------------------------------------------------
    demands = [0] + [c.demand for c in instance.customers]

    def demand_cb(i):
        return int(round(demands[manager.IndexToNode(i)]))

    routing.AddDimensionWithVehicleCapacity(
        routing.RegisterUnaryTransitCallback(demand_cb),
        0,
        [int(round(instance.capacity))] * instance.vehicles,
        True,
        "Capacity",
    )

    # --- time and time windows ----------------------------------------------
    services = [0.0] + [c.service for c in instance.customers]

    def time_cb(i, j):
        a, b = manager.IndexToNode(i), manager.IndexToNode(j)
        travel = float(d[a, b]) / instance.speed
        return int(round((travel + services[a]) * TIME_SCALE))

    # The horizon is soft here, exactly as it is in the QUBO and in the metric: the
    # dimension allows overrun up to twice the day, and returning late is charged
    # rather than forbidden. A hard horizon makes tight instances outright
    # infeasible, OR-Tools returns nothing, and the run silently degrades to the
    # greedy fallback -- which would look like the QUBO winning when in fact the
    # baseline never ran.
    horizon_units = int(round(instance.horizon * TIME_SCALE))
    routing.AddDimension(
        routing.RegisterTransitCallback(time_cb),
        horizon_units,  # waiting allowed
        2 * horizon_units,
        False,
        "Time",
    )
    time_dim = routing.GetDimensionOrDie("Time")

    for v in range(instance.vehicles):
        time_dim.SetCumulVarSoftUpperBound(routing.End(v), horizon_units, 200)

    urgency = urgency_scores(instance)
    for node, c in enumerate(instance.customers, start=1):
        idx = manager.NodeToIndex(node)
        time_dim.CumulVar(idx).SetRange(
            int(round(c.ready * TIME_SCALE)), 2 * horizon_units
        )
        # The window's close is soft, matching how the QUBO treats it and how the
        # metric charges it -- a hard close would make many instances infeasible
        # and the two solvers would no longer be answering the same question.
        # In the spoilage variant the penalty scales with urgency, pulling
        # perishable loads earlier.
        weight = 50 if variant != "spoilage" else int(round(50 + 400 * urgency[c.id]))
        time_dim.SetCumulVarSoftUpperBound(idx, int(round(c.due * TIME_SCALE)), weight)

    # --- thermal co-loading ---------------------------------------------------
    # The same constraint the QUBO carries: products whose permitted carriage bands
    # do not overlap cannot ride in one compartment. Given to *both* baselines, not
    # just the spoilage-aware one -- letting the classical solver build illegal
    # loads it is not told about would make the comparison meaningless.
    solver = routing.solver()
    products = [c.product for c in instance.customers]
    dest_ids = [c.dest_id for c in instance.customers]
    for a in range(n):
        for b in range(a + 1, n):
            if thermally_forbidden(products[a], dest_ids[a], products[b], dest_ids[b]):
                solver.Add(
                    routing.VehicleVar(manager.NodeToIndex(a + 1))
                    != routing.VehicleVar(manager.NodeToIndex(b + 1))
                )

    if variant == "spoilage":
        for v in range(instance.vehicles):
            time_dim.SetSpanCostCoefficientForVehicle(2, v)

    for v in range(instance.vehicles):
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.Start(v)))
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.End(v)))

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromSeconds(time_limit_s)

    assignment = routing.SolveWithParameters(params)
    runtime = time.perf_counter() - t0

    if assignment is None:
        return nearest_neighbour(instance, variant=variant)

    ids = [c.id for c in instance.customers]
    routes = []
    for v in range(instance.vehicles):
        stops = []
        idx = routing.Start(v)
        while not routing.IsEnd(idx):
            node = manager.IndexToNode(idx)
            if node != depot:
                stops.append(ids[node - 1])
            idx = assignment.Value(routing.NextVar(idx))
        routes.append(Route(vehicle=v, stops=stops))

    return Solution(routes=routes, solver=f"ortools-{variant}", runtime_s=runtime)


def nearest_neighbour(instance: Instance, variant: str = "cost") -> Solution:
    """Greedy fallback, also useful as a dispatcher-realistic 'static plan' baseline.

    Picks the next stop by distance, or by distance discounted by urgency when
    `variant='spoilage'` -- roughly what a human planner does with a map and a list
    of what spoils fastest.
    """
    t0 = time.perf_counter()
    by_id = {c.id: c for c in instance.customers}
    idx_of = {c.id: i + 1 for i, c in enumerate(instance.customers)}
    urgency = urgency_scores(instance) if variant == "spoilage" else {}
    d = instance.dist

    unassigned = [c.id for c in instance.customers]
    per_vehicle = max(1, -(-instance.n // instance.vehicles))
    routes = []
    for v in range(instance.vehicles):
        stops: list[int] = []
        load = 0.0
        node = 0
        while unassigned and len(stops) < per_vehicle:
            options = [
                c
                for c in unassigned
                if load + by_id[c].demand <= instance.capacity
                and compatible_load(
                    [(by_id[s].product, by_id[s].dest_id) for s in stops]
                    + [(by_id[c].product, by_id[c].dest_id)]
                )
            ]
            if not options:
                break
            if variant == "spoilage":
                pick = min(
                    options, key=lambda c: d[node, idx_of[c]] * (1.0 - 0.6 * urgency.get(c, 0.0))
                )
            else:
                pick = min(options, key=lambda c: d[node, idx_of[c]])
            stops.append(pick)
            load += by_id[pick].demand
            node = idx_of[pick]
            unassigned.remove(pick)
        routes.append(Route(vehicle=v, stops=stops))

    # anything left over goes on the emptiest vehicle it can legally ride in;
    # capacity and thermal violations are both caught by the metric
    for cid in unassigned:
        legal = [
            r
            for r in routes
            if compatible_load(
                [(by_id[c].product, by_id[c].dest_id) for c in r.stops]
                + [(by_id[cid].product, by_id[cid].dest_id)]
            )
        ]
        r = min(legal or routes, key=lambda rr: sum(by_id[c].demand for c in rr.stops))
        r.stops.append(cid)

    return Solution(
        routes=routes, solver=f"greedy-{variant}", runtime_s=time.perf_counter() - t0
    )
