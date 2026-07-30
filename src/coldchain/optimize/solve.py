"""Quantum-inspired solving: simulated annealing over the QUBO, decode, repair.

`neal.SimulatedAnnealingSampler` is the local quantum-inspired solver -- the same
annealing metaheuristic D-Wave hardware implements physically, run on CPU with no
cloud account and no per-run cost. Swapping in `LeapHybridSampler` or
`DWaveSampler` changes one line in `_sampler()`; the formulation is unchanged.

Annealers return infeasible samples routinely. Rather than discarding them (which
would silently bias results toward easy instances), infeasible decodes are repaired
by cheapest-insertion and the **repair rate is reported**, so a reader can see how
much of each result the annealer produced versus the repair heuristic.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import neal

from ..data.disruption import NONE, Disruption
from ..data.instance import Instance, Route, Solution
from ..evaluate.metrics import simulate
from ..predict.decay import compatible_load
from .encoding import Encoding
from .qubo import QuboBuild, build


@dataclass
class SolveStats:
    """Diagnostics that go into the report, not just the answer."""

    reads: int
    sweeps: int
    best_energy: float
    feasible_reads: int
    repaired: bool
    build_s: float
    anneal_s: float
    variables: int
    warm_started: bool = False

    @property
    def feasible_rate(self) -> float:
        return self.feasible_reads / self.reads if self.reads else 0.0


def _sampler():
    """The quantum-inspired sampler.

    One place to swap for D-Wave Leap hybrid or QPU access; nothing else in the
    codebase knows which sampler produced a sample.
    """
    return neal.SimulatedAnnealingSampler()


def solve(
    instance: Instance,
    c_spoil: float = 1.0,
    reads: int = 120,
    sweeps: int = 2000,
    seed: int | None = 0,
    warm_start: list[Route] | None = None,
    prebuilt: QuboBuild | None = None,
    rounds: int = 2,
    disruption: Disruption = NONE,
) -> tuple[Solution, SolveStats, QuboBuild]:
    """Solve `instance`, refining the elapsed-time estimate between rounds.

    The QUBO's spoilage and time-window terms both depend on `tau[t]`, the expected
    elapsed time at stop position t, which before solving can only be estimated from
    instance averages. That estimate is the formulation's weakest point.

    So it is measured rather than assumed: round 1 solves with the a-priori estimate,
    the resulting plan is simulated exactly, and the observed mean arrival time at
    each position replaces `tau` for round 2. The model is rebuilt and re-solved
    warm-started from the round-1 plan. This is a self-consistency loop -- the
    estimate the model is built on ends up agreeing with the behaviour the model
    produces -- and it costs one extra build per round, no extra variables.

    Candidates are ranked by the exact forward simulation, not by QUBO energy;
    energy optimises the proxy, and the proxy is not what the project claims to
    improve.
    """
    best: Solution | None = None
    stats: SolveStats | None = None
    qb = prebuilt
    tau: list[float] | None = None
    prior = warm_start

    for r in range(max(1, rounds)):
        candidate, cstats, qb = _solve_once(
            instance,
            c_spoil=c_spoil,
            reads=reads,
            sweeps=sweeps,
            seed=None if seed is None else seed + r,
            warm_start=prior,
            prebuilt=qb if r == 0 else None,
            tau_override=tau,
            disruption=disruption,
        )
        if best is None or simulate(instance, candidate, disruption).total_cost < simulate(
            instance, best, disruption
        ).total_cost:
            best, stats = candidate, cstats
        if r + 1 < max(1, rounds):
            tau = observed_tau(instance, candidate, qb.encoding.positions, disruption)
            prior = candidate.routes

    assert best is not None and stats is not None
    return best, stats, qb


def observed_tau(
    instance: Instance, solution: Solution, positions: int, disruption: Disruption = NONE
) -> list[float]:
    """Mean simulated arrival time at each stop position.

    Positions no vehicle reached keep a linear extrapolation from the ones that were
    reached, so the spoilage gradient stays monotonic in t -- a flat or non-monotonic
    tau would stop penalising late slots and defeat the whole term.
    """
    ev = simulate(instance, solution, disruption)
    buckets: dict[int, list[float]] = {}
    for s in ev.stops:
        buckets.setdefault(s.position, []).append(s.arrival_h)

    known = {p: sum(v) / len(v) for p, v in buckets.items()}
    if not known:
        return [float(t + 1) for t in range(positions)]

    step = (max(known.values()) - min(known.values())) / max(1, len(known) - 1) or 0.5
    base = known.get(0, min(known.values()))
    return [known.get(t, base + step * t) for t in range(positions)]


def _solve_once(
    instance: Instance,
    c_spoil: float,
    reads: int,
    sweeps: int,
    seed: int | None,
    warm_start: list[Route] | None,
    prebuilt: QuboBuild | None,
    tau_override: list[float] | None,
    disruption: Disruption = NONE,
) -> tuple[Solution, SolveStats, QuboBuild]:
    """One build-and-anneal pass. See `solve()` for the refinement loop."""
    t0 = time.perf_counter()
    qb = prebuilt or build(instance, c_spoil=c_spoil, tau_override=tau_override)
    build_s = time.perf_counter() - t0

    kwargs = dict(num_reads=reads, num_sweeps=sweeps)
    if seed is not None:
        kwargs["seed"] = seed
    seed_state = _warm_state(qb.encoding, warm_start, qb.bqm) if warm_start else None
    if seed_state:
        kwargs["initial_states"] = seed_state
        kwargs["initial_states_generator"] = "tile"

    t1 = time.perf_counter()
    sampleset = _sampler().sample(qb.bqm, **kwargs)
    anneal_s = time.perf_counter() - t1

    best: Solution | None = None
    best_score: tuple[int, float] = (2, float("inf"))
    feasible_reads = 0
    best_repaired = False

    for record in sampleset.data(["sample", "energy"]):
        routes, violations = qb.encoding.decode(dict(record.sample))
        clean = not violations
        if clean:
            feasible_reads += 1
        routes, repaired = repair(instance, routes)
        candidate = Solution(
            routes=routes,
            solver="qubo-sa",
            energy=float(record.energy),
            repaired=repaired or not clean,
        )
        # A cheap plan that cannot legally be driven is not a better plan. Rank on
        # feasibility first, cost second, so a violation can never win on price.
        result = simulate(instance, candidate, disruption)
        score = (0 if result.feasible else 1, result.total_cost)
        if score < best_score:
            best_score, best, best_repaired = score, candidate, candidate.repaired

    assert best is not None, "sampler returned no reads"

    # Horizon repair runs once, on the winner only. Running it per read would cost
    # hundreds of simulations per anneal for no benefit -- losing candidates are
    # discarded anyway.
    t2 = time.perf_counter()
    best.routes, rebalanced = rebalance_horizon(instance, best.routes, disruption=disruption)
    best.repaired = best.repaired or rebalanced
    best_repaired = best.repaired
    best.runtime_s = build_s + anneal_s + (time.perf_counter() - t2)

    stats = SolveStats(
        reads=reads,
        sweeps=sweeps,
        best_energy=float(sampleset.first.energy),
        feasible_reads=feasible_reads,
        repaired=best_repaired,
        build_s=build_s,
        anneal_s=anneal_s,
        variables=qb.num_vars,
        warm_started=bool(warm_start),
    )
    return best, stats, qb


def _warm_state(encoding: Encoding, routes: list[Route], bqm) -> dict | None:
    """Seed the annealer with a previous solution.

    Used on re-optimization after a disruption and between refinement rounds: most
    of the plan is still good, so starting from it converges far faster than
    starting from noise. Slack variables are seeded to zero, which is a valid if
    suboptimal starting point.

    Returns None when the plan cannot be represented in this encoding -- a repaired
    route can be longer than the encoding's positions. Seeding is an optimisation,
    never a requirement, so a cold start is the correct fallback.
    """
    try:
        state = encoding.encode(routes)
    except ValueError:
        return None
    return {v: state.get(v, 0) for v in bqm.variables}


def repair(instance: Instance, routes: list[Route]) -> tuple[list[Route], bool]:
    """Make a decoded plan serve every customer exactly once, within capacity.

    Cheapest insertion: each missing customer goes into the position that adds the
    least distance among vehicles with room. Deliberately simple -- a strong repair
    heuristic would do the optimizer's job and make the comparison meaningless.
    """
    by_id = {c.id: c for c in instance.customers}
    idx_of = {c.id: i + 1 for i, c in enumerate(instance.customers)}
    d = instance.dist

    seen: set[int] = set()
    changed = False
    cleaned: list[Route] = []
    for r in routes:
        stops = []
        for cid in r.stops:
            if cid in seen or cid not in by_id:
                changed = True
                continue
            seen.add(cid)
            stops.append(cid)
        cleaned.append(Route(vehicle=r.vehicle, stops=stops))

    # An annealed sample can put thermally incompatible products in one compartment.
    # Evicting the clashing minority is repair, not optimization: the load is
    # undeliverable as built, and no visit order fixes it. Evicted lines fall through
    # to the insertion pass below, which places them somewhere legal.
    cleaned, evicted = _evict_incompatible(instance, cleaned)
    if evicted:
        changed = True
        seen -= set(evicted)

    while len(cleaned) < instance.vehicles:
        cleaned.append(Route(vehicle=len(cleaned), stops=[]))

    loads = {r.vehicle: sum(by_id[c].demand for c in r.stops) for r in cleaned}
    missing = [c.id for c in instance.customers if c.id not in seen]
    # urgent shipments are placed first, so they get the good slots
    missing.sort(key=lambda cid: by_id[cid].due)

    for cid in missing:
        changed = True
        demand = by_id[cid].demand
        node = idx_of[cid]
        best = None
        for r in cleaned:
            if loads[r.vehicle] + demand > instance.capacity + 1e-9:
                continue
            # never insert a shipment into a compartment it cannot legally share
            if not compatible_load(
                [(by_id[c].product, by_id[c].dest_id) for c in r.stops]
                + [(by_id[cid].product, by_id[cid].dest_id)]
            ):
                continue
            for pos in range(len(r.stops) + 1):
                prev = 0 if pos == 0 else idx_of[r.stops[pos - 1]]
                nxt = 0 if pos == len(r.stops) else idx_of[r.stops[pos]]
                delta = d[prev, node] + d[node, nxt] - d[prev, nxt]
                if best is None or delta < best[0]:
                    best = (delta, r, pos)
        if best is None:
            # No legal home: prefer a truck it is at least thermally compatible
            # with, and only then the emptiest. Overload is caught by the metric.
            legal = [
                r for r in cleaned
                if compatible_load(
                    [(by_id[c].product, by_id[c].dest_id) for c in r.stops]
                    + [(by_id[cid].product, by_id[cid].dest_id)]
                )
            ]
            r = min(legal or cleaned, key=lambda rr: loads[rr.vehicle])
            r.stops.append(cid)
            loads[r.vehicle] += demand
        else:
            _, r, pos = best
            r.stops.insert(pos, cid)
            loads[r.vehicle] += demand

    return cleaned, changed


def _evict_incompatible(
    instance: Instance, routes: list[Route]
) -> tuple[list[Route], list[int]]:
    """Remove the smallest set of lines that makes each compartment carriable.

    Products are grouped by their permitted temperature band. The group holding the
    most pallets stays, since it is the most expensive to move; everything whose band
    conflicts with it is evicted for reinsertion elsewhere. Ties break on pallet
    count, so the result does not depend on dictionary ordering.
    """
    by_id = {c.id: c for c in instance.customers}
    evicted: list[int] = []

    for r in routes:
        if compatible_load([(by_id[c].product, by_id[c].dest_id) for c in r.stops]):
            continue

        keep: list[int] = []
        # seed with the heaviest single product, then admit whatever still fits
        by_weight = sorted(
            r.stops, key=lambda c: (-by_id[c].demand, by_id[c].product, c)
        )
        for cid in by_weight:
            if compatible_load(
                [(by_id[c].product, by_id[c].dest_id) for c in keep]
                + [(by_id[cid].product, by_id[cid].dest_id)]
            ):
                keep.append(cid)
            else:
                evicted.append(cid)
        # preserve the annealer's visit order among the lines that stayed
        r.stops = [c for c in r.stops if c in set(keep)]

    return routes, evicted


def rebalance_horizon(
    instance: Instance,
    routes: list[Route],
    max_moves: int = 6,
    disruption: Disruption = NONE,
) -> tuple[list[Route], bool]:
    """Move stops off vehicles that cannot get home before the depot closes.

    The QUBO charges an overrun through an estimated-time term, which is a proxy;
    a route can still overrun once exact travel, waiting, and service are simulated.
    This is feasibility repair, not optimization: it only relocates stops from
    routes that finish past the horizon, and only when the exact simulation says
    the move helps. Moves are counted toward the reported repair rate.
    """
    moved = False
    for _ in range(max_moves):
        ev = simulate(instance, Solution(routes=routes, solver="probe"), disruption)
        over = [r for r in ev.routes if r.finish_h > instance.horizon + 1e-6 and r.stops]
        if not over:
            break

        worst = max(over, key=lambda r: r.finish_h)
        source = next(r for r in routes if r.vehicle == worst.vehicle)
        best = None

        by_id = {c.id: c for c in instance.customers}
        for cid in list(source.stops):
            for target in routes:
                if target.vehicle == source.vehicle:
                    continue
                # Relieving an overrun must not create an illegal load: a truck that
                # gets home on time with ruined cargo is not an improvement.
                if not compatible_load(
                    [(by_id[c].product, by_id[c].dest_id) for c in target.stops]
                    + [(by_id[cid].product, by_id[cid].dest_id)]
                ):
                    continue
                for pos in range(len(target.stops) + 1):
                    trial = [
                        Route(
                            vehicle=r.vehicle,
                            stops=(
                                [c for c in r.stops if c != cid]
                                if r.vehicle == source.vehicle
                                else (
                                    r.stops[:pos] + [cid] + r.stops[pos:]
                                    if r.vehicle == target.vehicle
                                    else list(r.stops)
                                )
                            ),
                        )
                        for r in routes
                    ]
                    tev = simulate(instance, Solution(routes=trial, solver="probe"), disruption)
                    overrun = sum(
                        max(0.0, rr.finish_h - instance.horizon) for rr in tev.routes
                    )
                    key = (overrun, tev.total_cost)
                    if best is None or key < best[0]:
                        best = (key, trial)

        current_overrun = sum(
            max(0.0, rr.finish_h - instance.horizon) for rr in ev.routes
        )
        if best is None or best[0][0] >= current_overrun - 1e-9:
            break  # no move reduces the overrun; stop rather than churn
        routes = best[1]
        moved = True

    return routes, moved


def reoptimize(
    instance: Instance,
    current: Solution,
    disruption: Disruption,
    completed: set[int] | None = None,
    c_spoil: float = 1.0,
    reads: int = 80,
    sweeps: int = 1200,
    seed: int | None = 0,
) -> tuple[Solution, SolveStats]:
    """Re-plan the unfinished part of a route set after a disruption.

    Completed stops are frozen and removed from the problem; only what remains is
    re-encoded, so the model shrinks as the day progresses. The previous plan seeds
    the annealer, which is what makes re-optimization fast enough to be usable
    between stops rather than only before dispatch.
    """
    completed = completed or set()
    remaining = [c.id for c in instance.customers if c.id not in completed]
    if not remaining:
        return current, SolveStats(0, 0, 0.0, 0, False, 0.0, 0.0, 0)

    # Vehicles still on the road. A broken-down vehicle keeps whatever it already
    # delivered but takes no further stops; its remaining load is redistributed.
    active = [r.vehicle for r in current.routes if r.vehicle not in disruption.broken_down]
    if not active:
        return current, SolveStats(0, 0, 0.0, 0, False, 0.0, 0.0, 0)

    sub = instance.subset(remaining, name=f"{instance.name}-replan")
    sub.vehicles = len(active)

    remaining_set = set(remaining)
    prior = [
        Route(vehicle=i, stops=[c for c in _stops_of(current, v) if c in remaining_set])
        for i, v in enumerate(active)
    ]

    solution, stats, _ = solve(
        sub,
        c_spoil=c_spoil,
        reads=reads,
        sweeps=sweeps,
        seed=seed,
        warm_start=[r for r in prior if r.stops] or None,
        disruption=disruption,
    )

    # Stitch the replanned tail back onto what each vehicle has already delivered,
    # so the result is a full-day plan that can be scored against the full instance.
    # Comparing a tail-only plan to a whole-day plan would count every completed
    # stop as unserved and make re-optimization look catastrophic.
    replanned = {active[r.vehicle]: r.stops for r in solution.routes}
    stitched = [
        Route(
            vehicle=r.vehicle,
            stops=[c for c in r.stops if c in completed] + replanned.get(r.vehicle, []),
        )
        for r in current.routes
    ]

    replan = Solution(
        routes=stitched,
        solver="qubo-sa-replan",
        runtime_s=solution.runtime_s,
        energy=solution.energy,
        repaired=solution.repaired,
    )

    # Only commit an improvement. Re-optimization is free to explore, but a
    # dispatcher does not tear up a working plan for a worse one -- and without this
    # guard a re-solve that happens to land badly would be reported as the system's
    # disruption response. Keeping the incumbent is a valid response.
    if simulate(instance, replan, disruption).total_cost >= simulate(
        instance, current, disruption
    ).total_cost:
        kept = Solution(
            routes=current.routes,
            solver="qubo-sa-replan-kept",
            runtime_s=solution.runtime_s,
            energy=solution.energy,
        )
        return kept, stats

    return replan, stats


def _stops_of(solution: Solution, vehicle: int) -> list[int]:
    for r in solution.routes:
        if r.vehicle == vehicle:
            return r.stops
    return []
