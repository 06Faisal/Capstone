"""Vehicle routing with time windows, solved with Google OR-Tools (paper, Section IV).

Path-cheapest-arc first solution, improved by guided local search. Temperature classes are allowed-vehicle
sets, incompatible shipments get different-vehicle constraints, and the quality-aware objective adds each
stop's arrival time weighted by how fast its cargo loses value (the linearised term of equation 3).
"""
from dataclasses import dataclass, field
from typing import Optional

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

PAISE = 100  # costs are integers in paise
BIG = 10**12  # the solver works in 64-bit integers; nothing passed to it may exceed this


def _int(x: float) -> int:
    """A whole number the solver can hold, whatever was passed in."""
    if x != x:  # NaN
        return 0
    return int(max(-BIG, min(BIG, round(x))))


@dataclass
class VrpInput:
    km: list[list[float]]  # node 0 is where every vehicle starts
    minutes: list[list[float]]  # travel time including traffic
    service: list[float]
    windows: list[tuple[float, float]]  # minutes since the start time; soft upper bound
    load: list[float]
    capacity: list[float]  # one entry per vehicle
    cost_per_km: float
    cost_per_late_minute: float
    value_per_minute: list[float] = field(default_factory=list)  # ₹ lost per minute of delay, per node
    allowed: dict[int, list[int]] = field(default_factory=dict)  # node -> vehicles allowed
    separate: list[tuple[int, int]] = field(default_factory=list)  # nodes that must not share a vehicle
    return_to_start: bool = True
    start_minute: float = 0.0
    balance_per_minute: float = 0.0  # ₹ per minute of the longest route
    drop_cost: float = 0.0  # ₹ charged for leaving a stop out; 0 = every stop must be visited
    max_work_minutes: float = 0.0  # driving and service per vehicle; 0 = no limit
    max_span_minutes: float = 0.0  # from leaving to coming back, waits included; 0 = no limit


def solve(inp: VrpInput, seconds: float) -> Optional[list[list[int]]]:
    """Returns the nodes each vehicle visits, in order, or None if no feasible plan exists."""
    n, nv = len(inp.km), len(inp.capacity)
    manager = pywrapcp.RoutingIndexManager(n, nv, 0)
    routing = pywrapcp.RoutingModel(manager)
    node = manager.IndexToNode

    km_cost = [[_int(inp.km[i][j] * inp.cost_per_km * PAISE) if (inp.return_to_start or j != 0) else 0 for j in range(n)] for i in range(n)]
    arc = routing.RegisterTransitCallback(lambda a, b: km_cost[node(a)][node(b)])
    routing.SetArcCostEvaluatorOfAllVehicles(arc)

    travel = [[_int(inp.minutes[i][j] + inp.service[i]) if (inp.return_to_start or j != 0) else 0 for j in range(n)] for i in range(n)]
    time_cb = routing.RegisterTransitCallback(lambda a, b: travel[node(a)][node(b)])
    horizon = 24 * 60
    routing.AddDimension(time_cb, horizon, horizon, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")
    if inp.balance_per_minute:
        time_dim.SetGlobalSpanCostCoefficient(_int(inp.balance_per_minute * PAISE))
    if inp.max_span_minutes:
        for v in range(nv):
            time_dim.SetSpanUpperBoundForVehicle(_int(inp.max_span_minutes), v)
    if inp.max_work_minutes:  # the same travel and service, without waiting: what the driver actually works
        routing.AddDimension(time_cb, 0, _int(inp.max_work_minutes), True, "Work")
    late = int(round(inp.cost_per_late_minute * PAISE))
    for i in range(1, n):
        idx = manager.NodeToIndex(i)
        time_dim.CumulVar(idx).SetMin(min(horizon, max(0, _int(inp.windows[i][0]))))
        time_dim.SetCumulVarSoftUpperBound(idx, min(horizon, max(0, _int(inp.windows[i][1]))), late)
    for v in range(nv):
        time_dim.CumulVar(routing.Start(v)).SetValue(min(horizon, max(0, _int(inp.start_minute))))
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.End(v)))

    if inp.value_per_minute:
        # A second dimension mirrors arrival time so it can carry the freshness cost (OR-Tools allows one soft bound per variable).
        routing.AddDimension(time_cb, horizon, horizon, False, "Freshness")
        fresh = routing.GetDimensionOrDie("Freshness")
        for i in range(1, n):
            idx = manager.NodeToIndex(i)
            routing.solver().Add(fresh.CumulVar(idx) == time_dim.CumulVar(idx))
            coef = _int(inp.value_per_minute[i] * PAISE)
            if coef > 0:
                fresh.SetCumulVarSoftUpperBound(idx, 0, coef)

    units = [max(0, _int(x * 100)) for x in inp.load]
    load_cb = routing.RegisterUnaryTransitCallback(lambda a: units[node(a)])
    routing.AddDimensionWithVehicleCapacity(load_cb, 0, [max(0, _int(c * 100)) for c in inp.capacity], True, "Load")

    for i, vehicles in inp.allowed.items():
        routing.VehicleVar(manager.NodeToIndex(i)).SetValues([-1, *vehicles])  # -1 lets the node be dropped
    if inp.drop_cost:
        for i in range(1, n):  # a stop that cannot fit is left out (and reported) instead of making the plan fail
            routing.AddDisjunction([manager.NodeToIndex(i)], _int(inp.drop_cost * PAISE))
    solver = routing.solver()
    for a, b in inp.separate:  # on different vehicles, unless one of them is left out (-1)
        va, vb = routing.VehicleVar(manager.NodeToIndex(a)), routing.VehicleVar(manager.NodeToIndex(b))
        solver.Add(solver.Max(va == -1, va != vb) == 1)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(seconds * 1000))
    solution = routing.SolveWithParameters(params)
    if solution is None:
        params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
        solution = routing.SolveWithParameters(params)
    if solution is None:
        return None
    routes = []
    for v in range(nv):
        i, r = solution.Value(routing.NextVar(routing.Start(v))), []
        while not routing.IsEnd(i):
            r.append(node(i))
            i = solution.Value(routing.NextVar(i))
        routes.append(r)
    return routes
