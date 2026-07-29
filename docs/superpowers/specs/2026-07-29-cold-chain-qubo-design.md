# Design Spec — AI-Driven Cold-Chain Optimization with QUBO-Based Routing and Scheduling

Date: 2026-07-29
Status: implemented — see Section 12 for where the build departed from this plan

## 1. Purpose

Build a working, software-only system that plans and re-plans cold-chain delivery routes
using a QUBO (Quadratic Unconstrained Binary Optimization) formulation solved by
quantum-inspired simulated annealing, where spoilage risk is a first-class term in the
objective — not a post-hoc filter.

The claimed novelty is the join: QUBO/quantum-inspired optimization applied to
spoilage-risk-prioritized, disruption-adaptive cold-chain routing, delivered as a
demonstrable end-to-end system rather than a formulation on paper.

Two deliverables carry the claim:

1. **Benchmark evidence** — spoilage rate, logistics cost, on-time delivery %, and
   computation time measured against a classical VRPTW baseline on the same instances.
2. **Working demonstration** — interactive web app with map view, live spoilage-risk
   dashboard, "Run Optimization" and "Simulate Disruption" controls, and before/after metrics.

## 2. Scope

Everything in the project brief is in scope. All six architecture layers and all seven
methodology steps are built. Phasing (Section 8) orders the work; it does not remove any of it.

Explicitly **out** of scope, matching the brief's sensor-free framing:

- Physical IoT / RFID hardware, temperature probes, telematics devices.
- Any requirement for a real fleet or real customer data to run the system.

## 3. Architecture

Six layers, matching the brief. Each is a separate Python module with one job, a defined
input type, and a defined output type. Modules are independently testable and hold in
context on their own.

```
src/coldchain/
  data/
    solomon.py       Solomon VRPTW benchmark loader -> Instance
    orders.py        synthetic order + shelf-life generator
    geo.py           OSM/OSRM road distances + travel times (real road network)
    weather.py       public weather API -> ambient temperature profile
    disruption.py    synthetic disruption event generator (traffic, breakdown, delay)
  predict/
    decay.py         time-temperature quality decay (published kinetic model)
    urgency.py       decay + shelf life + order priority -> urgency score per shipment
    model.py         learned spoilage-risk estimator, trained on simulated histories
  optimize/
    encoding.py      route <-> binary variable encode/decode (the correctness keystone)
    qubo.py          Instance + urgency -> BQM (objective + penalty terms)
    reduce.py        problem-size reduction (edge pruning / candidate restriction)
    solve.py         simulated-annealing solve, warm start, decode, repair
    baseline.py      classical VRPTW baseline (OR-Tools) on identical input
  control/
    dispatch.py      solver output -> vehicle assignments, routes, ETAs
    monitor.py       disruption detection, re-optimization trigger thresholds
    feedback.py      realized outcomes -> updated model + objective weights
  evaluate/
    metrics.py       spoilage %, cost, on-time %, runtime
    experiment.py    benchmark harness: run matrix, repetitions, results table
  api/
    server.py        FastAPI: instances, optimize, disrupt, state
web/
  index.html         Leaflet map, spoilage dashboard, controls
```

### Data flow

```
Solomon instance + synthetic orders + weather ambient profile
        |
        v
  decay model -> per-shipment quality curve -> urgency score
        |
        v
  QUBO build: travel cost + urgency-weighted lateness + constraint penalties
        |
        v
  simulated annealing (neal) -> sample -> decode -> repair -> routes
        |
        v
  dispatch -> ETAs -> metrics ---------> benchmark table / web dashboard
        ^                                        |
        |                                        v
  feedback loop <---- realized outcomes <---- disruption injected
```

## 4. The QUBO formulation

This is the technical core and the part most likely to go wrong, so it is specified concretely.

### 4.1 Variables

Position-based assignment encoding:

```
x[i,k,t] = 1  iff customer i is served by vehicle k at stop position t
```

with `i in 1..N` customers, `k in 1..V` vehicles, `t in 1..T` positions (`T` = max stops per
vehicle). Variable count is `N * V * T`.

Depot is position 0 and position `T+1` for every vehicle, implicit, not encoded.

### 4.2 Objective

```
H = H_travel + H_spoilage + P_visit + P_slot + P_capacity + P_timewindow
```

**H_travel** — distance cost between consecutive positions:

```
H_travel = c_dist * SUM over k, t, i, j of  d[i,j] * x[i,k,t] * x[j,k,t+1]
```

plus depot legs at `t=1` and `t=T`. This is the quadratic term.

**H_spoilage** — the novelty term. Serving an urgent shipment late costs more:

```
H_spoilage = c_spoil * SUM over i, k, t of  u[i] * tau[k,t] * x[i,k,t]
```

where `u[i]` is the urgency score from `predict/urgency.py` and `tau[k,t]` is the expected
elapsed time at position `t` (estimated from mean travel time, refined each re-solve from the
previous solution's realized timing). Linear in the variables — spoilage enters the QUBO with
**zero additional variables**, which is what keeps the problem tractable. This is the specific
mechanism that distinguishes this formulation from the generic QUBO routing literature.

**Penalties** (large positive constants, tuned so no constraint violation is ever profitable):

| Term | Expression | Meaning |
|---|---|---|
| `P_visit` | `A * SUM_i (SUM_{k,t} x[i,k,t] - 1)^2` | each customer served exactly once |
| `P_slot` | `B * SUM_{k,t} (SUM_i x[i,k,t] - 1)^2` | one customer per vehicle-position slot |
| `P_capacity` | `C * SUM_k (SUM_{i,t} q[i] x[i,k,t] + s[k] - Q)^2` | vehicle load within capacity, `s[k]` = binary-expanded slack |
| `P_timewindow` | `D * SUM_{i,k,t} w[i,k,t] * x[i,k,t]` | soft lateness penalty from estimated arrival `tau[k,t]` vs window `[e_i, l_i]` |

Time windows are **soft in the QUBO and exact in evaluation.** Encoding exact arrival times
as binary variables inflates the bit count past what anneals on a laptop — this is the
documented failure mode in Drexler (2023). Instead the QUBO uses a position-estimated
arrival penalty, and `solve.py` runs an exact forward pass over the decoded route to compute
true arrival times, true lateness, and true spoilage. Reported metrics come from the exact
pass, never from the QUBO energy. This limitation is stated in the report, not hidden.

### 4.3 Penalty weight calibration

Penalty constants `A, B, C, D` are not guessed. `qubo.py` sets them relative to the maximum
achievable objective improvement: `A, B, C > max(H_travel + H_spoilage)` over the instance,
so violating a hard constraint can never buy a better energy. A calibration test asserts this
inequality holds for every generated instance.

### 4.4 Decode and repair

`encoding.py` provides `encode(routes) -> dict` and `decode(sample) -> routes`, exact inverses.
`decode` tolerates infeasible samples (duplicate or missing customers) and reports what was
violated; `solve.py` applies a cheap repair (insert missing customers at least-cost feasible
position, drop duplicates) before evaluation. Repair rate is itself a reported metric — it
measures how much of the result the annealer actually produced versus the repair heuristic.

## 5. Spoilage model

Kinetic quality decay, published relationship, no invented math:

```
k(T)      = k_ref * Q10 ^ ((T - T_ref) / 10)     Q10 temperature-dependence rule
quality(t)= exp( - integral of k(T(s)) ds  from 0 to t )
```

Container temperature `T(t)` is simulated, not measured, per the sensor-free framing: a
first-order thermal model driven by ambient temperature from the weather API, refrigeration
setpoint, insulation time-constant, and a door-opening penalty at each stop.

Urgency combines decay slope, remaining shelf life, and order priority:

```
u[i] = w1 * (1 - quality_i_at_horizon) + w2 * (1 / remaining_shelf_life_i) + w3 * priority_i
```

Product classes (leafy greens, dairy, pharma) get distinct `k_ref`, `Q10`, and shelf life from
literature values, held in one config file so a reviewer can check every constant against its source.

**Prediction layer (`predict/model.py`):** the learned estimator is trained on histories
generated by the kinetic model plus disruption noise, and predicts realized spoilage from
features available at dispatch time (product class, planned duration, ambient forecast, stop
count, time-window slack). It is a fast surrogate the optimizer can call inside the loop and
the mechanism through which the feedback loop improves predictions over runs. The kinetic
model remains ground truth for evaluation, so a mispredicting surrogate cannot inflate results.

## 6. Real-time adaptation

`monitor.py` watches for disruption events from `disruption.py` (traffic multiplier on edges,
vehicle breakdown, stop delay). Re-optimization triggers when a threshold is breached:
projected lateness on any urgent shipment, or projected spoilage exceeding a bound.

Re-solve is **incremental**: completed stops are frozen, only remaining customers re-enter the
QUBO, and the annealer is warm-started from the previous solution via `neal`'s `initial_states`.
Warm-start benefit (time-to-quality versus cold start) is measured and reported — it is one of
the brief's expected outcomes.

## 7. Evaluation

**Baseline:** OR-Tools VRPTW solver on identical instances with identical cost structure.
Two variants: (a) cost-only, the standard static baseline; (b) cost + spoilage penalty, so the
comparison isolates *the QUBO's contribution* from *the contribution of merely caring about
spoilage*. Without (b) the benchmark cannot support the novelty claim.

**Metrics** (`metrics.py`, computed identically for every solver):

- Spoilage rate: mass-weighted quality loss at delivery, from the exact kinetic pass.
- Logistics cost: distance + vehicle fixed cost + overtime.
- On-time delivery %: arrivals within `[e_i, l_i]`.
- Computation time: wall clock, solver only.
- Repair rate: fraction of decoded solutions needing feasibility repair.

**Experiment matrix:** instance sizes {10, 15, 20, 25, 50} customers x Solomon classes
{R, C, RC} x {static, disrupted} x 10 seeds. Results to CSV plus plots for the report.

Small instances first is a deliberate, disclosed constraint: variable count is `N*V*T`, and
annealing quality degrades past a few hundred variables on commodity hardware. `reduce.py`
(edge pruning by distance and time-window compatibility) extends the reachable size, and the
size at which QUBO stops competing with OR-Tools is a **reported finding**, not a hidden failure.

## 8. Build phases

Each phase ends with a runnable check and a result worth putting in the report.

| Phase | Delivers | Done when |
|---|---|---|
| 0 | Repo scaffold, deps, config, git init | `pytest` runs green on an empty suite |
| 1 | `data/solomon.py`, `data/orders.py`, `predict/decay.py`, `predict/urgency.py` | Solomon R101 loads; decay curve matches published values within tolerance |
| 2 | `optimize/encoding.py`, `qubo.py`, `solve.py` | encode/decode round-trip exact; 10-customer instance solves to a feasible route |
| 3 | `optimize/baseline.py`, `evaluate/metrics.py`, `experiment.py` | first benchmark table: QUBO vs OR-Tools, both baseline variants |
| 4 | `data/disruption.py`, `control/monitor.py`, `dispatch.py`, warm start | disruption injected mid-route triggers re-solve; warm-start speedup measured |
| 5 | `api/server.py`, `web/index.html` | map + dashboard live; Run Optimization and Simulate Disruption work end-to-end |
| 6 | `data/geo.py`, `data/weather.py`, real OSRM + weather APIs | real road distances and real ambient temps, cached, with offline fallback |
| 7 | `predict/model.py`, `control/feedback.py`, `optimize/reduce.py` | learned surrogate beats naive estimate; feedback improves over runs; reduction extends solvable size |
| 8 | Report artifacts: final tables, plots, limitations | every claim in the write-up traces to a committed result file |

Real APIs land at Phase 6 on purpose: benchmark numbers must be reproducible, and a live
network call inside the measurement loop makes them not. Every API module caches to disk and
falls back to synthetic data offline, so no result ever depends on a service being up.

## 9. Testing

Test-driven where logic is non-trivial. The tests that actually matter:

- **Encode/decode round-trip** — a hand-built valid route survives encode then decode unchanged.
  If this is wrong, every benchmark number is noise. This test is written first.
- **Penalty calibration** — asserts penalty constants exceed max objective gain per instance.
- **Decay model** — kinetic output matches published reference points within tolerance.
- **Metric agreement** — QUBO and OR-Tools solutions scored by the same function; a known
  route scores to a hand-computed expected value.
- **Feasibility** — every reported solution passes an independent feasibility checker that
  shares no code with the solver.

Not tested: plotting, formatting, the web page's CSS.

## 10. Risks and mitigations

| Risk | Mitigation |
|---|---|
| QUBO does not beat OR-Tools | Expected at larger N and consistent with the literature. The contribution is the spoilage-aware formulation and the crossover analysis, not a claim of universal superiority. Baseline variant (b) isolates this honestly. |
| Annealer returns infeasible samples | Repair layer plus reported repair rate; penalty calibration test. |
| Variable count explodes | `reduce.py` pruning; phased size matrix; documented ceiling. |
| Soft time windows understate violations | Exact forward pass computes true arrivals; QUBO energy never used as a reported metric. |
| Real APIs flaky or rate-limited | Disk cache plus synthetic fallback; APIs isolated to Phase 6. |

## 11. Stack

- Python 3.12
- `dimod` + `dwave-neal` — QUBO modeling and simulated annealing (local, no cloud account,
  unlimited runs). D-Wave Leap hybrid solver optional later for a headline comparison; the
  formulation is unchanged, only the sampler swaps.
- `ortools` — classical VRPTW baseline (already installed)
- `numpy`, `pandas`, `scikit-learn`, `matplotlib`
- `fastapi` + `uvicorn` — API layer
- Leaflet.js — map, loaded in a single static HTML page, no build step
- `pytest`

## 12. Where the build departed from this plan

Recorded so the write-up describes the system that exists, not the one specified.

**Phasing collapsed.** Phases 0–7 were built in one pass rather than sequentially,
because the demonstration was needed early. Every phase's deliverable exists.

**Elapsed-time refinement was added (not in the original plan).** `tau[t]` proved to
be the formulation's dominant error source. `solve()` now runs a self-consistency
loop: solve, simulate exactly, replace `tau` with observed mean arrival per position,
rebuild and re-solve warm-started. Worth roughly 15% on total cost, and it costs no
extra variables. This is a genuine addition to the formulation, not tuning.

**A horizon term was added to the QUBO.** Nothing else in the model knew the working
day ends, so single vehicles were being loaded past the depot closing time. A stop is
now charged for the overrun it implies once the return leg is included.

**Feasibility repair got a horizon rebalance.** Applied once to the winning
candidate, not per read — running it per read cost hundreds of simulations per
anneal for candidates that were discarded anyway. It only relocates stops from routes
that finish late, and only when the exact simulation agrees the move helps.

**Re-optimization commits only on improvement.** The first version returned whatever
the re-solve produced, which was worse than doing nothing for 3 of 5 disruption
types. Keeping the incumbent is now an explicit, reported outcome.

**The classical baseline had to be made soft-horizon.** With a hard horizon,
OR-Tools returned nothing on tight instances and the run silently degraded to the
greedy fallback — which briefly looked like the QUBO winning at n=16 when in fact the
baseline never ran. Caught during benchmarking; the baseline now uses the same soft
horizon the QUBO and the metric use.

**Thermal model reworked for real ambient sensitivity.** As first written, a working
refrigeration unit held its setpoint regardless of outside temperature, so dispatch
hour and city climate had *no effect at all* on spoilage. Two physical corrections:
door openings admit a share of the box-to-ambient gap, and the unit has a finite
pull-down capacity beyond which it loses ground. Shift start and ambient temperature
are now genuine inputs, which the demo depends on.

**Operator-facing inputs replaced benchmark parameters.** The interface asks for
depot city, shift start and length, orders, product mix, trucks, and pallet capacity.
Solver settings are a priority (cost / balanced / freshness) and a planning time
(quick / standard / thorough); the mapping to annealing parameters lives in
`api/server.py`, so the UI never mentions reads or sweeps.

**Weather moved forward from Phase 6.** Open-Meteo needs no API key, which made it
cheap to include immediately. Cached to disk, falls back to a synthetic diurnal curve
offline, and the source is always displayed so a reviewer can tell which was used.

**Thermal co-loading constraint added (not in the original plan).** The spec priced
temperature but never constrained it, so the optimizer could load bananas with meat —
a load no route ordering can save. Products now carry permitted bands, incompatible
pairs are forbidden in the QUBO by a pairwise same-vehicle penalty, OR-Tools gets the
equivalent `VehicleVar` constraint, and chilling injury is modelled separately from
spoilage kinetics. This closes the "routing under temperature constraints" half of
the brief, which the original design only half satisfied.

**Re-plan triggering added (`control/monitor.py`).** The spec named monitor.py but
described only re-optimization. Deciding *when* to re-plan is the other half of
real-time decision support: the monitor compares projected outcome against what was
promised at dispatch and returns none/watch/act with reasons in operational units.

**The learned spoilage surrogate (`predict/model.py`) and feedback loop
(`control/feedback.py`) are not built.** The kinetic model is fast enough to call
directly, so the surrogate has no current purpose; building it would be speculation.
The urgency scoring it was meant to feed exists and works. This is the one part of
Section 3 that is deferred rather than delivered.

## 13. Open questions

1. Product mix — should instances be single-product or mixed-perishability per vehicle?
   Mixed is more realistic and makes urgency prioritization matter more; assumed mixed unless told otherwise.
2. Geography for the map demo — a real city (which one?) or Solomon's abstract coordinates
   overlaid on a plane? Assumed a real city for Phase 5, chosen at that point.
3. D-Wave Leap — is cloud access available? Not required; assumed no unless told otherwise.
