"""Vehicle routing with time windows, solved with Google OR-Tools (paper, Section IV).

Path-cheapest-arc first solution, improved by guided local search. Temperature classes are allowed-vehicle
sets, incompatible shipments get different-vehicle constraints, and the quality-aware objective adds each
stop's arrival time weighted by how fast its cargo loses value (the linearised term of equation 3).
"""
import math
import time
from dataclasses import dataclass, field
from typing import Optional

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from . import config

PAISE = 100  # costs are integers in paise
BIG = 10**12  # the solver works in 64-bit integers; nothing passed to it may exceed this


def _int(x: float) -> int:
    """A whole number the solver can hold, whatever was passed in."""
    if x != x:  # NaN
        return 0
    return int(max(-BIG, min(BIG, round(x))))


@dataclass
class VrpInput:
    km: list[list[float]]  # node 0 is where vehicles start unless `starts` says otherwise
    minutes: list[list[float]]  # travel time including traffic
    service: list[float]
    windows: list[tuple[float, float]]  # minutes since the start time; soft upper bound
    load: list[float]  # change in what is on board at the node: negative where goods are dropped, positive where collected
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
    flexible_start: bool = False  # each vehicle may leave at start_minute or later (the solver picks when); else exactly then
    starts: list[int] = field(default_factory=list)  # the node each vehicle starts and ends at (its depot); empty: all at node 0
    pairs: list[tuple[int, int]] = field(default_factory=list)  # (collect, drop): same vehicle, collected first


HORIZON = 48 * 60  # minutes into the operating day; past 24:00 for a night shift (see planner.minute_of)


def solve(inp: VrpInput, seconds: float) -> Optional[list[list[int]]]:
    """Returns the nodes each vehicle visits, in order, or None if no feasible plan exists."""
    solved = solve_with_times(inp, seconds)
    return solved[0] if solved else None


def solve_with_times(inp: VrpInput, seconds: float) -> Optional[tuple[list[list[int]], list[float]]]:
    """The nodes each vehicle visits, in order, and when it leaves; None if no feasible plan exists."""
    n, nv = len(inp.km), len(inp.capacity)
    starts = inp.starts or [0] * nv
    depots = set(starts)
    manager = pywrapcp.RoutingIndexManager(n, nv, starts, starts)
    routing = pywrapcp.RoutingModel(manager)
    node = manager.IndexToNode
    stops = [i for i in range(n) if i not in depots]

    km_cost = [[_int(inp.km[i][j] * inp.cost_per_km * PAISE) if (inp.return_to_start or j not in depots) else 0 for j in range(n)] for i in range(n)]
    arc = routing.RegisterTransitCallback(lambda a, b: km_cost[node(a)][node(b)])
    routing.SetArcCostEvaluatorOfAllVehicles(arc)

    travel = [[_int(inp.minutes[i][j] + inp.service[i]) if (inp.return_to_start or j not in depots) else 0 for j in range(n)] for i in range(n)]
    time_cb = routing.RegisterTransitCallback(lambda a, b: travel[node(a)][node(b)])
    horizon = HORIZON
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
    for i in stops:
        idx = manager.NodeToIndex(i)
        time_dim.CumulVar(idx).SetMin(min(horizon, max(0, _int(inp.windows[i][0]))))
        time_dim.SetCumulVarSoftUpperBound(idx, min(horizon, max(0, _int(inp.windows[i][1]))), late)
    for v in range(nv):
        leave = min(horizon, max(0, _int(inp.start_minute)))
        if inp.flexible_start:  # e.g. a night route leaves in the evening; minimising the time out makes it leave just in time
            time_dim.CumulVar(routing.Start(v)).SetRange(leave, horizon)
        else:
            time_dim.CumulVar(routing.Start(v)).SetValue(leave)
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.End(v)))

    if inp.value_per_minute:
        # A second dimension mirrors arrival time so it can carry the freshness cost (OR-Tools allows one soft bound per variable).
        routing.AddDimension(time_cb, horizon, horizon, False, "Freshness")
        fresh = routing.GetDimensionOrDie("Freshness")
        for i in stops:
            idx = manager.NodeToIndex(i)
            routing.solver().Add(fresh.CumulVar(idx) == time_dim.CumulVar(idx))
            coef = _int(inp.value_per_minute[i] * PAISE)
            if coef > 0:
                fresh.SetCumulVarSoftUpperBound(idx, 0, coef)

    # What is on board: the solver chooses how much leaves the depot (never more than the truck holds); it falls at each
    # drop and rises at each collection, and must stay between empty and full all the way.
    units = [_int(x * 100) for x in inp.load]
    load_cb = routing.RegisterUnaryTransitCallback(lambda a: units[node(a)])
    routing.AddDimensionWithVehicleCapacity(load_cb, 0, [max(0, _int(c * 100)) for c in inp.capacity], False, "Load")

    for i, vehicles in inp.allowed.items():
        routing.VehicleVar(manager.NodeToIndex(i)).SetValues([-1, *vehicles])  # -1 lets the node be dropped
    if inp.drop_cost:
        for i in stops:  # a stop that cannot fit is left out (and reported) instead of making the plan fail
            routing.AddDisjunction([manager.NodeToIndex(i)], _int(inp.drop_cost * PAISE))
    solver = routing.solver()
    for p, d in inp.pairs:  # collected and dropped by the same vehicle, collection first; both or neither
        pi, di = manager.NodeToIndex(p), manager.NodeToIndex(d)
        routing.AddPickupAndDelivery(pi, di)
        solver.Add(routing.VehicleVar(pi) == routing.VehicleVar(di))
        solver.Add(routing.ActiveVar(pi) == routing.ActiveVar(di))
        solver.Add(time_dim.CumulVar(pi) <= time_dim.CumulVar(di))
    for a, b in inp.separate:  # on different vehicles, unless one of them is left out (-1)
        va, vb = routing.VehicleVar(manager.NodeToIndex(a)), routing.VehicleVar(manager.NodeToIndex(b))
        solver.Add(solver.Max(va == -1, va != vb) == 1)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(seconds * 1000))
    # Stop early once the search has gone STALL_SECONDS without finding a cheaper plan: on most days the best plan is
    # found well inside the time limit, and the office waits for this. `seconds` stays the upper bound for hard days.
    best = [math.inf, time.monotonic()]

    def _on_solution():
        cost, now = routing.CostVar().Value(), time.monotonic()
        if cost < best[0]:
            best[0], best[1] = cost, now
        elif now - best[1] >= config.STALL_SECONDS:
            routing.solver().FinishCurrentSearch()
    routing.AddAtSolutionCallback(_on_solution)
    solution = routing.SolveWithParameters(params)
    if solution is None:
        params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
        solution = routing.SolveWithParameters(params)
    if solution is None:
        return None
    routes, leaves = [], []
    for v in range(nv):
        i, r = solution.Value(routing.NextVar(routing.Start(v))), []
        while not routing.IsEnd(i):
            r.append(node(i))
            i = solution.Value(routing.NextVar(i))
        routes.append(r)
        leaves.append(float(solution.Value(time_dim.CumulVar(routing.Start(v)))))
    return routes, leaves
