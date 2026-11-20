"""The two-step planner, kept only for the comparison in compare_planners.py (the app uses the joint solver).

Step 1, OR-Tools CP-SAT: which truck carries each shipment. Each truck of a type gets a home shop spread over
that type's shops (farthest-point start, then k-medoids on road km); a shipment costs the km from its shop to
its truck's home shop. Capacity and keep-apart rules are constraints.
Step 2, OR-Tools routing: the stop order for each truck on its own.
"""
from ortools.sat.python import cp_model

from app import vrp

LEAVE_OUT = 10**9
SCALE = 100


def _homes(km, nodes: list[int], k: int, rounds: int = 20) -> list[int]:
    homes = [nodes[0]]
    while len(homes) < k:
        homes.append(max(nodes, key=lambda i: min(km[i][h] for h in homes)))
    for _ in range(rounds):
        groups = {h: [] for h in homes}
        for i in nodes:
            groups[min(homes, key=lambda h: km[i][h])].append(i)
        homes = [min(g, key=lambda c: sum(km[i][c] for i in g)) if g else h for h, g in groups.items()]
    return homes


def assign(inp: vrp.VrpInput, seconds: float) -> list[list[int]]:
    n_trucks, stops = len(inp.capacity), range(1, len(inp.km))
    home: dict[int, int] = {}
    for v in range(n_trucks):
        if v in home:
            continue
        same = [u for u in range(n_trucks) if all((u in inp.allowed[i]) == (v in inp.allowed[i]) for i in stops)]
        mine = [i for i in stops if v in inp.allowed[i]]
        for u, h in zip(same, _homes(inp.km, mine, min(len(same), len(mine))) if mine else []):
            home[u] = h
        for u in same:
            home.setdefault(u, 0)
    m = cp_model.CpModel()
    x = {(i, v): m.NewBoolVar(f"x{i}_{v}") for i in stops for v in inp.allowed[i]}
    served = []
    for i in stops:
        on = [x[i, v] for v in inp.allowed[i]]
        m.Add(sum(on) <= 1)
        served.append(sum(on))
    for v in range(n_trucks):
        m.Add(sum(round(inp.load[i] * SCALE) * x[i, v] for i in stops if v in inp.allowed[i]) <= round(inp.capacity[v] * SCALE))
    for a, b in inp.separate:
        for v in set(inp.allowed[a]) & set(inp.allowed[b]):
            m.AddBoolOr([x[a, v].Not(), x[b, v].Not()])
    m.Minimize(sum(round(inp.km[i][home[v]] * SCALE) * var for (i, v), var in x.items()) + sum(LEAVE_OUT * (1 - s) for s in served))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_workers = 1
    out: list[list[int]] = [[] for _ in range(n_trucks)]
    if solver.Solve(m) in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for (i, v), var in x.items():
            if solver.Value(var):
                out[v].append(i)
    return out


def _one_truck(inp: vrp.VrpInput, keep: list[int], v: int) -> vrp.VrpInput:
    idx = [0, *keep]
    pick = lambda xs: [xs[i] for i in idx]  # noqa: E731
    return vrp.VrpInput(km=[pick(inp.km[i]) for i in idx], minutes=[pick(inp.minutes[i]) for i in idx], service=pick(inp.service), windows=pick(inp.windows),
                        load=pick(inp.load), capacity=[inp.capacity[v]], cost_per_km=inp.cost_per_km, cost_per_late_minute=inp.cost_per_late_minute,
                        value_per_minute=pick(inp.value_per_minute), return_to_start=inp.return_to_start, start_minute=inp.start_minute, drop_cost=inp.drop_cost)


def solve(inp: vrp.VrpInput, seconds: float):
    """Same inputs and answer shape as app.vrp.solve, but assignment first (half the time), then routing."""
    if len(inp.capacity) == 1:
        return vrp.solve(inp, seconds)
    groups = assign(inp, seconds / 2)
    busy = max(1, sum(1 for g in groups if g))
    out = []
    for v, group in enumerate(groups):
        order = vrp.solve(_one_truck(inp, group, v), seconds / 2 / busy) if group else [[]]
        out.append([group[j - 1] for j in (order or [[]])[0]])
    return out
