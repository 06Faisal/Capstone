"""Binary variable encoding for the routing QUBO.

Position-based assignment:

    x[i, k, t] = 1  iff customer i is served by vehicle k at stop position t

with i over customer *indices* (0-based into `instance.customers`), k over vehicles,
and t over stop positions 1..T. The depot is implicit at position 0 and after the
final stop, so it never consumes variables.

Variable count is `n * vehicles * positions`. That product is the binding constraint
on problem size for annealing, which is why `positions` defaults to a tight bound
rather than n.

Encode and decode must be exact inverses. If they are not, every benchmark number
this project produces is noise -- hence the round-trip test is the first test in
the suite.
"""

from __future__ import annotations

import math

from ..data.instance import Instance, Route, Solution

Var = tuple[int, int, int]


def positions_for(instance: Instance, slack: int = 1) -> int:
    """Stop positions per vehicle.

    A perfectly balanced plan gives each vehicle ceil(n / vehicles) stops; `slack`
    extra positions let the optimizer shift load between vehicles. More slack means
    more variables, so this is deliberately small.
    """
    return min(instance.n, math.ceil(instance.n / max(1, instance.vehicles)) + slack)


class Encoding:
    """Maps (customer index, vehicle, position) triples to variable labels."""

    def __init__(self, instance: Instance, positions: int | None = None):
        self.instance = instance
        self.n = instance.n
        self.vehicles = instance.vehicles
        self.positions = positions or positions_for(instance)
        self.ids = [c.id for c in instance.customers]
        self.index_of = {c.id: i for i, c in enumerate(instance.customers)}

    @property
    def num_vars(self) -> int:
        return self.n * self.vehicles * self.positions

    def var(self, i: int, k: int, t: int) -> Var:
        """Variable label. Tuples keep the QUBO readable when debugging."""
        return (i, k, t)

    def all_vars(self):
        for i in range(self.n):
            for k in range(self.vehicles):
                for t in range(self.positions):
                    yield (i, k, t)

    def encode(self, routes: list[Route]) -> dict[Var, int]:
        """Routes -> a complete variable assignment.

        Raises if a route is longer than the encoding can represent, rather than
        silently truncating -- a truncated encode would make the round-trip test
        pass while losing customers.
        """
        sample = {v: 0 for v in self.all_vars()}
        for r in routes:
            if r.vehicle >= self.vehicles:
                raise ValueError(f"vehicle {r.vehicle} outside encoding ({self.vehicles})")
            if len(r.stops) > self.positions:
                raise ValueError(
                    f"route of {len(r.stops)} stops exceeds {self.positions} positions"
                )
            for t, cid in enumerate(r.stops):
                sample[(self.index_of[cid], r.vehicle, t)] = 1
        return sample

    def decode(self, sample: dict[Var, int]) -> tuple[list[Route], list[str]]:
        """Variable assignment -> routes, plus a list of constraint violations.

        Decoding never fails on an infeasible sample. Annealers return infeasible
        samples routinely; the caller decides whether to repair or discard, and the
        violation list is what makes that decision (and the reported repair rate)
        possible.
        """
        violations: list[str] = []
        slots: dict[tuple[int, int], list[int]] = {}

        for var, val in sample.items():
            # Auxiliary variables (capacity slack bits) share the sample but carry
            # no routing meaning, so they are skipped by shape rather than by name.
            if not val or not isinstance(var, tuple) or not isinstance(var[0], int):
                continue
            i, k, t = var
            slots.setdefault((k, t), []).append(i)

        assigned: dict[int, tuple[int, int]] = {}
        for (k, t), members in sorted(slots.items()):
            if len(members) > 1:
                violations.append(f"vehicle {k} position {t} holds {len(members)} customers")
            for i in members:
                if i in assigned:
                    violations.append(f"customer {self.ids[i]} assigned more than once")
                    continue
                assigned[i] = (k, t)

        missing = [self.ids[i] for i in range(self.n) if i not in assigned]
        if missing:
            violations.append(f"unserved customers: {missing}")

        routes = []
        for k in range(self.vehicles):
            stops = sorted(
                (t, i) for i, (kk, t) in assigned.items() if kk == k
            )
            routes.append(Route(vehicle=k, stops=[self.ids[i] for _, i in stops]))

        return routes, violations

    def round_trip_ok(self, routes: list[Route]) -> bool:
        """True if `routes` survives encode-then-decode unchanged."""
        decoded, violations = self.decode(self.encode(routes))
        if violations:
            return False
        original = {r.vehicle: r.stops for r in routes if r.stops}
        returned = {r.vehicle: r.stops for r in decoded if r.stops}
        return original == returned


def solution_from_sample(
    encoding: Encoding, sample: dict[Var, int], solver: str, **kwargs
) -> tuple[Solution, list[str]]:
    """Decode a sample into a Solution, carrying violations back to the caller."""
    routes, violations = encoding.decode(sample)
    return Solution(routes=routes, solver=solver, **kwargs), violations
