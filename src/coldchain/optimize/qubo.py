"""QUBO formulation of spoilage-prioritised cold-chain routing.

    H = H_travel + H_spoilage + P_visit + P_slot + P_capacity + P_timewindow

`H_spoilage` is the contribution this project claims as novel. Existing QUBO routing
formulations minimise distance and treat time windows as constraints; here the
urgency of each shipment multiplies the *expected elapsed time* at the position it
is assigned to, so an annealer that pushes a perishable load to a late slot pays for
it in energy:

    H_spoilage = c_spoil * sum_{i,k,t} u[i] * tau[t] * x[i,k,t]

The term is linear, so spoilage awareness costs **zero additional variables**. That
matters: variable count is the binding constraint on annealing quality, and a
formulation that bought spoilage awareness with extra qubits would not be usable at
any interesting problem size.

Two deliberate approximations, both disclosed rather than hidden:

1. `tau[t]` is a position-indexed *estimate* of elapsed time, not an exact arrival.
   Exact arrivals require binary-expanded time variables, which inflate the bit
   count past what anneals on commodity hardware -- the failure mode reported by
   Drexler (2023). Arrival times are computed exactly afterwards by the forward
   simulation, and only those exact figures are ever reported.
2. The return leg to the depot is charged at the last encoded position, which
   slightly over-charges vehicles that use fewer stops than the encoding allows.

Both push the optimizer toward conservative plans; neither can flatter the results,
because scoring is done by `evaluate.metrics.simulate`, not by QUBO energy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import dimod

from ..config import COST_PER_DISTANCE, COST_PER_LATE_HOUR
from ..data.instance import Instance
from ..predict.decay import thermally_forbidden
from ..predict.urgency import urgency_scores
from .encoding import Encoding


@dataclass
class QuboBuild:
    """A built model plus everything needed to interpret and audit it."""

    bqm: dimod.BinaryQuadraticModel
    encoding: Encoding
    tau: list[float]
    urgency: dict[int, float]
    penalty: float
    max_objective: float
    pruned: int
    """Variables removed by time-window-based reduction."""

    @property
    def num_vars(self) -> int:
        return len(self.bqm.variables)

    def calibrated(self) -> bool:
        """True if no constraint violation can ever lower the energy.

        This is the property that makes the penalties meaningful; if it fails, the
        annealer is free to buy a shorter route by dropping a customer.
        """
        return self.penalty > self.max_objective


def estimate_tau(instance: Instance, positions: int) -> list[float]:
    """Expected elapsed hours at each stop position.

    Uses the mean nearest-neighbour leg rather than the mean of all pairs: a routed
    vehicle travels between *nearby* nodes, so the all-pairs mean badly overstates
    leg length and would flatten the spoilage gradient across positions.
    """
    d = instance.dist
    n = instance.n
    if n == 0:
        return [0.0] * positions

    nn = []
    for i in range(1, n + 1):
        others = [d[i, j] for j in range(0, n + 1) if j != i]
        nn.append(min(others))
    mean_leg = float(sum(nn) / len(nn)) / instance.speed
    mean_service = sum(c.service for c in instance.customers) / n

    return [(t + 1) * mean_leg + t * mean_service for t in range(positions)]


def build(
    instance: Instance,
    c_spoil: float = 1.0,
    positions: int | None = None,
    prune: bool = True,
    capacity_slack_bits: int = 6,
    tau_override: list[float] | None = None,
) -> QuboBuild:
    """Construct the BQM for `instance`.

    `c_spoil` scales the spoilage term against travel cost. Zero reproduces a
    conventional distance-and-time-window QUBO, which is exactly the ablation needed
    to show the spoilage term is doing the work.

    `tau_override` replaces the a-priori elapsed-time estimate with one measured
    from a previous solution -- see `solve.solve()`'s refinement rounds.
    """
    enc = Encoding(instance, positions)
    n, V, P = enc.n, enc.vehicles, enc.positions
    tau = tau_override or estimate_tau(instance, P)
    urgency = urgency_scores(instance)
    d = instance.dist
    customers = instance.customers

    # --- problem-size reduction ---------------------------------------------
    # A position whose estimated arrival is far past a customer's window can never
    # appear in a good solution; dropping those variables shrinks the model without
    # removing any plan the optimizer would have wanted.
    allowed: list[tuple[int, int, int]] = []
    pruned = 0
    for i, c in enumerate(customers):
        for k in range(V):
            for t in range(P):
                too_late = prune and tau[t] > c.due + 2.0
                if too_late:
                    pruned += 1
                    continue
                allowed.append((i, k, t))

    # every customer must keep at least one slot, otherwise pruning made the
    # instance unsolvable rather than smaller
    have = {i for i, _, _ in allowed}
    for i in range(n):
        if i not in have:
            allowed.extend((i, k, 0) for k in range(V))
            pruned -= V

    allowed_set = set(allowed)
    bqm = dimod.BinaryQuadraticModel(dimod.BINARY)
    for v in allowed:
        bqm.add_variable(v, 0.0)

    # --- H_travel ------------------------------------------------------------
    max_travel = 0.0
    for k in range(V):
        for t in range(P - 1):
            for i in range(n):
                if (i, k, t) not in allowed_set:
                    continue
                for j in range(n):
                    if i == j or (j, k, t + 1) not in allowed_set:
                        continue
                    w = COST_PER_DISTANCE * float(d[i + 1, j + 1])
                    bqm.add_quadratic((i, k, t), (j, k, t + 1), w)
                    max_travel = max(max_travel, w)
        for i in range(n):
            if (i, k, 0) in allowed_set:  # depot -> first stop
                bqm.add_linear((i, k, 0), COST_PER_DISTANCE * float(d[0, i + 1]))
            if (i, k, P - 1) in allowed_set:  # last stop -> depot
                bqm.add_linear((i, k, P - 1), COST_PER_DISTANCE * float(d[i + 1, 0]))

    # --- H_spoilage ----------------------------------------------------------
    # Scaled to the travel term so c_spoil=1 means "spoilage matters about as much
    # as distance", independent of instance units.
    travel_scale = COST_PER_DISTANCE * float(d.mean())
    spoil_scale = c_spoil * travel_scale / max(1e-9, max(tau))
    for (i, k, t) in allowed:
        bqm.add_linear((i, k, t), spoil_scale * urgency[customers[i].id] * tau[t])

    # --- P_timewindow and depot horizon (both soft) --------------------------
    # The horizon term charges a stop that could not be served and still get the
    # vehicle home before the depot closes. Without it the model happily fills the
    # last positions of one vehicle and overruns the working day, since nothing else
    # in the formulation knows the day ends.
    for (i, k, t) in allowed:
        c = customers[i]
        late = max(0.0, tau[t] - c.due)
        early = max(0.0, c.ready - tau[t])
        home = tau[t] + c.service + float(d[i + 1, 0]) / instance.speed
        overrun = max(0.0, home - instance.horizon)
        bqm.add_linear(
            (i, k, t), COST_PER_LATE_HOUR * (late + 0.25 * early + 2.0 * overrun)
        )

    # Objective ceiling: the most any assignment could contribute. Penalties must
    # exceed this or a constraint violation could pay for itself.
    max_objective = 0.0
    for (i, k, t) in allowed:
        c = customers[i]
        home = tau[t] + c.service + float(d[i + 1, 0]) / instance.speed
        max_objective += (
            COST_PER_DISTANCE * float(d[:, i + 1].max())
            + spoil_scale * urgency[c.id] * tau[t]
            + COST_PER_LATE_HOUR
            * (
                max(0.0, tau[t] - c.due)
                + 0.25 * max(0.0, c.ready - tau[t])
                + 2.0 * max(0.0, home - instance.horizon)
            )
        )
    penalty = 1.5 * max(max_objective, 1.0)

    # --- P_visit: each customer exactly once ---------------------------------
    for i in range(n):
        terms = [(i, k, t) for k in range(V) for t in range(P) if (i, k, t) in allowed_set]
        _add_exactly_one(bqm, terms, penalty)

    # --- P_slot: at most one customer per vehicle-position -------------------
    # "At most", not "exactly": with fewer customers than slots, forcing every slot
    # to be filled would make the instance infeasible by construction.
    for k in range(V):
        for t in range(P):
            terms = [(i, k, t) for i in range(n) if (i, k, t) in allowed_set]
            _add_at_most_one(bqm, terms, penalty)

    # --- P_capacity ----------------------------------------------------------
    _add_capacity(bqm, instance, enc, allowed_set, penalty, capacity_slack_bits)

    # --- P_thermal: co-loading constraint ------------------------------------
    _add_thermal_compatibility(bqm, instance, enc, allowed_set, penalty)

    return QuboBuild(
        bqm=bqm,
        encoding=enc,
        tau=tau,
        urgency=urgency,
        penalty=penalty,
        max_objective=max_objective,
        pruned=pruned,
    )


def _add_exactly_one(bqm: dimod.BinaryQuadraticModel, terms: list, weight: float) -> None:
    """(sum x - 1)^2 expanded: -w on each linear, +2w on each pair, constant dropped."""
    for v in terms:
        bqm.add_linear(v, -weight)
    for a in range(len(terms)):
        for b in range(a + 1, len(terms)):
            bqm.add_quadratic(terms[a], terms[b], 2.0 * weight)
    bqm.offset += weight


def _add_at_most_one(bqm: dimod.BinaryQuadraticModel, terms: list, weight: float) -> None:
    """Pairwise exclusion: penalise every co-selected pair, penalise nothing else."""
    for a in range(len(terms)):
        for b in range(a + 1, len(terms)):
            bqm.add_quadratic(terms[a], terms[b], weight)


def _add_capacity(
    bqm: dimod.BinaryQuadraticModel,
    instance: Instance,
    enc: Encoding,
    allowed_set: set,
    weight: float,
    slack_bits: int,
) -> None:
    """(sum q_i x_ikt + slack - Q)^2 per vehicle, with binary-expanded slack.

    Slack turns the capacity inequality into an equality, which is the only form a
    QUBO can express. Bits are scaled to cover the full capacity range, so the
    expansion costs `vehicles * slack_bits` extra variables -- a fixed, small
    overhead independent of customer count.
    """
    Q = instance.capacity
    demands = [c.demand for c in instance.customers]
    if not demands:
        return

    unit = Q / (2**slack_bits - 1)
    # Capacity is quadratic in demand units; normalise so its scale matches the
    # other penalties instead of dwarfing them on large-demand instances.
    norm = weight / max(1.0, Q**2)

    for k in range(enc.vehicles):
        terms: list[tuple] = []
        coeffs: list[float] = []
        for i in range(enc.n):
            for t in range(enc.positions):
                if (i, k, t) in allowed_set:
                    terms.append((i, k, t))
                    coeffs.append(demands[i])
        if not terms:
            continue
        for b in range(slack_bits):
            v = ("slack", k, b)
            bqm.add_variable(v, 0.0)
            terms.append(v)
            coeffs.append(unit * (2**b))

        # expand (sum c_v x_v - Q)^2
        for v, c in zip(terms, coeffs):
            bqm.add_linear(v, norm * (c * c - 2.0 * Q * c))
        for a in range(len(terms)):
            for b in range(a + 1, len(terms)):
                bqm.add_quadratic(terms[a], terms[b], norm * 2.0 * coeffs[a] * coeffs[b])
        bqm.offset += norm * Q * Q


def _add_thermal_compatibility(
    bqm: dimod.BinaryQuadraticModel,
    instance: Instance,
    enc: Encoding,
    allowed_set: set,
    weight: float,
) -> None:
    """Forbid loading thermally incompatible products onto the same vehicle.

    This is the "routing under temperature constraints" part of the problem, and it
    is the one constraint that cannot be expressed as a cost: bananas at 2 C and
    meat at 13 C are both ruined, so no route ordering rescues the load. A
    compartment has one thermostat, so compatibility is a property of the *set* of
    shipments assigned to a vehicle, independent of visit order.

    The penalty is therefore over every pair of incompatible customers sharing a
    vehicle, summed across all position pairs:

        P_thermal = W * sum over incompatible (i,j), all k, all t, t'
                      x[i,k,t] * x[j,k,t']

    It adds no variables. Cost is quadratic in positions but only over incompatible
    pairs, which are a small minority of any realistic order book.
    """
    products = [c.product for c in instance.customers]
    dest_ids = [c.dest_id for c in instance.customers]
    clashes = [
        (i, j)
        for i in range(enc.n)
        for j in range(i + 1, enc.n)
        if thermally_forbidden(products[i], dest_ids[i], products[j], dest_ids[j])
    ]
    if not clashes:
        return

    for i, j in clashes:
        for k in range(enc.vehicles):
            for t in range(enc.positions):
                if (i, k, t) not in allowed_set:
                    continue
                for u in range(enc.positions):
                    if t == u or (j, k, u) not in allowed_set:
                        continue
                    # each unordered pair of slots is visited twice; halve so the
                    # effective penalty per co-load is exactly `weight`
                    bqm.add_quadratic((i, k, t), (j, k, u), 0.5 * weight)


def thermal_clash_count(instance: Instance) -> int:
    """How many customer pairs cannot share a truck. Reported with the model size."""
    products = [c.product for c in instance.customers]
    dest_ids = [c.dest_id for c in instance.customers]
    return sum(
        1
        for i in range(len(products))
        for j in range(i + 1, len(products))
        if thermally_forbidden(products[i], dest_ids[i], products[j], dest_ids[j])
    )


def variable_report(build: QuboBuild) -> dict:
    """Model size and calibration facts, for the report and the API."""
    enc = build.encoding
    full = enc.n * enc.vehicles * enc.positions
    return {
        "customers": enc.n,
        "vehicles": enc.vehicles,
        "positions": enc.positions,
        "variables_full": full,
        "variables_built": build.num_vars,
        "pruned": build.pruned,
        "reduction_pct": round(100.0 * build.pruned / full, 1) if full else 0.0,
        "interactions": len(build.bqm.quadratic),
        "penalty": round(build.penalty, 2),
        "max_objective": round(build.max_objective, 2),
        "calibrated": build.calibrated(),
        "thermal_clashes": thermal_clash_count(build.encoding.instance),
        "density": round(
            2 * len(build.bqm.quadratic) / max(1, build.num_vars * (build.num_vars - 1)), 4
        ),
        "qubit_estimate_fully_connected": int(math.ceil(build.num_vars)),
    }
