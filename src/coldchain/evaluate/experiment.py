"""Benchmark harness: the run matrix behind the report's tables.

Run it directly:

    python -m coldchain.evaluate.experiment --sizes 8,12,16,20 --seeds 5

Every solver on every instance is scored by `metrics.simulate`, so rows are directly
comparable. Results go to `results/benchmark.csv` one row per (instance, solver,
condition), plus a printed summary grouped by size -- the crossover analysis, which
is the actual finding, needs the per-size breakdown rather than a single mean.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from ..data.disruption import NONE, random_disruption
from ..data.solomon import generate
from ..optimize.baseline import solve_baseline
from ..optimize.qubo import build, variable_report
from ..optimize.solve import reoptimize, solve
from .metrics import simulate

RESULTS = Path("results")


@dataclass
class Row:
    instance: str
    size: int
    kind: str
    seed: int
    condition: str
    solver: str
    total_cost: float
    travel_cost: float
    spoilage_pct: float
    on_time_pct: float
    distance: float
    late_hours: float
    vehicles_used: int
    runtime_s: float
    feasible: bool
    repaired: bool
    variables: int
    feasible_read_pct: float


def run_matrix(
    sizes: list[int],
    kinds: list[str],
    seeds: int,
    vehicles: int = 3,
    reads: int = 100,
    sweeps: int = 2000,
    rounds: int = 2,
    c_spoil: float = 1.0,
) -> list[Row]:
    rows: list[Row] = []

    for size in sizes:
        for kind in kinds:
            for seed in range(seeds):
                inst = generate(n=size, kind=kind, vehicles=vehicles, seed=seed)
                qb = build(inst, c_spoil=c_spoil)
                nvars = qb.num_vars

                plans = {}
                for name in ("ortools-cost", "ortools-spoilage", "qubo"):
                    if name == "qubo":
                        sol, stats, _ = solve(
                            inst,
                            c_spoil=c_spoil,
                            reads=reads,
                            sweeps=sweeps,
                            rounds=rounds,
                            prebuilt=qb,
                        )
                        read_pct = 100 * stats.feasible_rate
                    else:
                        sol = solve_baseline(inst, variant=name.split("-", 1)[1])
                        read_pct = float("nan")

                    plans[name] = sol
                    ev = simulate(inst, sol)
                    rows.append(
                        Row(
                            instance=inst.name,
                            size=size,
                            kind=kind,
                            seed=seed,
                            condition="static",
                            solver=name,
                            total_cost=ev.total_cost,
                            travel_cost=ev.travel_cost,
                            spoilage_pct=100 * ev.spoilage_rate,
                            on_time_pct=ev.on_time_pct,
                            distance=ev.distance,
                            late_hours=ev.late_hours,
                            vehicles_used=ev.vehicles_used,
                            runtime_s=ev.runtime_s,
                            feasible=ev.feasible,
                            repaired=sol.repaired,
                            variables=nvars if name == "qubo" else 0,
                            feasible_read_pct=read_pct,
                        )
                    )

                # --- disrupted conditions: hold the plan, change the world ---
                for dkind in ("traffic", "breakdown"):
                    dis = random_disruption(inst, seed=seed + 100, kind=dkind)
                    for name, sol in plans.items():
                        ev = simulate(inst, sol, dis)
                        rows.append(
                            Row(
                                instance=inst.name,
                                size=size,
                                kind=kind,
                                seed=seed,
                                condition=f"disrupted-{dkind}",
                                solver=name,
                                total_cost=ev.total_cost,
                                travel_cost=ev.travel_cost,
                                spoilage_pct=100 * ev.spoilage_rate,
                                on_time_pct=ev.on_time_pct,
                                distance=ev.distance,
                                late_hours=ev.late_hours,
                                vehicles_used=ev.vehicles_used,
                                runtime_s=ev.runtime_s,
                                feasible=ev.feasible,
                                repaired=sol.repaired,
                                variables=0,
                                feasible_read_pct=float("nan"),
                            )
                        )

                    # only the QUBO system re-optimizes live; that is the capability
                    # being measured, so the classical plans stay as dispatched
                    sol = plans["qubo"]
                    done = {r.stops[0] for r in sol.routes if r.stops}
                    t0 = time.perf_counter()
                    new, stats = reoptimize(
                        inst, sol, dis, completed=done, c_spoil=c_spoil, reads=reads // 2
                    )
                    replan_s = time.perf_counter() - t0
                    ev = simulate(inst, new, dis)
                    rows.append(
                        Row(
                            instance=inst.name,
                            size=size,
                            kind=kind,
                            seed=seed,
                            condition=f"replanned-{dkind}",
                            solver="qubo-replan",
                            total_cost=ev.total_cost,
                            travel_cost=ev.travel_cost,
                            spoilage_pct=100 * ev.spoilage_rate,
                            on_time_pct=ev.on_time_pct,
                            distance=ev.distance,
                            late_hours=ev.late_hours,
                            vehicles_used=ev.vehicles_used,
                            runtime_s=replan_s,
                            feasible=ev.feasible,
                            repaired=new.repaired,
                            variables=stats.variables,
                            feasible_read_pct=100 * stats.feasible_rate
                            if stats.reads
                            else float("nan"),
                        )
                    )

                print(
                    f"  {inst.name:<16} qubo {simulate(inst, plans['qubo']).total_cost:8.0f}"
                    f"  ort-cost {simulate(inst, plans['ortools-cost']).total_cost:8.0f}"
                    f"  ort-spoil {simulate(inst, plans['ortools-spoilage']).total_cost:8.0f}"
                    f"  ({nvars} vars)",
                    flush=True,
                )

    return rows


def write_csv(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(asdict(rows[0])))
        writer.writeheader()
        for r in rows:
            writer.writerow(asdict(r))


def summarise(rows: list[Row]) -> str:
    """Per-size comparison. The crossover point is the finding, not the mean."""
    static = [r for r in rows if r.condition == "static"]
    sizes = sorted({r.size for r in static})
    out = [
        "",
        "Static instances -- median over seeds, all solvers scored by the same simulation",
        "",
        f"{'size':>5} {'solver':<18} {'cost':>9} {'spoilage%':>10} {'on-time%':>9} {'runtime s':>10} {'feasible':>9}",
        "-" * 76,
    ]

    for size in sizes:
        for solver in ("ortools-cost", "ortools-spoilage", "qubo"):
            sel = [r for r in static if r.size == size and r.solver == solver]
            if not sel:
                continue
            out.append(
                f"{size:>5} {solver:<18} "
                f"{statistics.median(r.total_cost for r in sel):>9.0f} "
                f"{statistics.median(r.spoilage_pct for r in sel):>10.2f} "
                f"{statistics.median(r.on_time_pct for r in sel):>9.1f} "
                f"{statistics.median(r.runtime_s for r in sel):>10.3f} "
                f"{sum(r.feasible for r in sel)}/{len(sel):<7}"
            )
        out.append("")

    # gap to the best classical solver, per size -- where QUBO stops competing
    out += ["QUBO cost gap vs best classical baseline (negative = QUBO cheaper)", ""]
    for size in sizes:
        gaps = []
        for seed in sorted({r.seed for r in static if r.size == size}):
            grp = {
                r.solver: r.total_cost
                for r in static
                if r.size == size and r.seed == seed
            }
            if "qubo" in grp and len(grp) >= 2:
                best_classical = min(v for k, v in grp.items() if k != "qubo")
                gaps.append(100 * (grp["qubo"] - best_classical) / best_classical)
        if gaps:
            out.append(
                f"  n={size:<3} median {statistics.median(gaps):+6.1f}%   "
                f"best {min(gaps):+6.1f}%   worst {max(gaps):+6.1f}%"
            )

    # disruption response
    out += ["", "Disruption response -- QUBO plan, held vs re-optimized", ""]
    for dkind in ("traffic", "breakdown"):
        held = [r for r in rows if r.condition == f"disrupted-{dkind}" and r.solver == "qubo"]
        fixed = [r for r in rows if r.condition == f"replanned-{dkind}"]
        if not held or not fixed:
            continue
        pairs = [
            (h.total_cost, f.total_cost)
            for h in held
            for f in fixed
            if h.instance == f.instance
        ]
        improved = sum(1 for a, b in pairs if b < a - 1e-6)
        out.append(
            f"  {dkind:<10} held {statistics.median(a for a, _ in pairs):8.0f}"
            f"  ->  replanned {statistics.median(b for _, b in pairs):8.0f}"
            f"   improved in {improved}/{len(pairs)} cases"
            f"   median replan {statistics.median(f.runtime_s for f in fixed):.2f}s"
        )

    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cold-chain QUBO benchmark")
    ap.add_argument("--sizes", default="8,12,16,20")
    ap.add_argument("--kinds", default="R,C,RC")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--vehicles", type=int, default=3)
    ap.add_argument("--reads", type=int, default=100)
    ap.add_argument("--sweeps", type=int, default=2000)
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--c-spoil", type=float, default=1.0)
    ap.add_argument("--out", default=str(RESULTS / "benchmark.csv"))
    args = ap.parse_args(argv)

    sizes = [int(s) for s in args.sizes.split(",")]
    kinds = [k.strip() for k in args.kinds.split(",")]

    print(f"Running {len(sizes) * len(kinds) * args.seeds} instances...")
    t0 = time.perf_counter()
    rows = run_matrix(
        sizes,
        kinds,
        args.seeds,
        vehicles=args.vehicles,
        reads=args.reads,
        sweeps=args.sweeps,
        rounds=args.rounds,
        c_spoil=args.c_spoil,
    )
    elapsed = time.perf_counter() - t0

    out = Path(args.out)
    write_csv(rows, out)
    report = summarise(rows)
    print(report)
    print(f"\n{len(rows)} rows -> {out}   ({elapsed:.1f}s total)")

    summary_path = out.with_suffix(".txt")
    summary_path.write_text(report, encoding="utf8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
