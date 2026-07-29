# Cold-Chain Optimization with QUBO-Based Routing and Scheduling

A working, sensor-free system that plans and re-plans refrigerated delivery rounds
using a QUBO (Quadratic Unconstrained Binary Optimization) formulation solved by
quantum-inspired simulated annealing, where **spoilage risk is a term in the
objective**, not a filter applied afterwards.

No IoT hardware. Container temperature is simulated from the refrigeration
setpoint, the door-opening history of the route, and real ambient temperature from
a public weather service.

## Run it

```bash
pip install -r requirements.txt
```

```bash
python app.py
```

Open <http://127.0.0.1:8000>. The console walks through three steps: load a shift,
plan the round, then report a disruption and re-plan the stops not yet delivered.

Tests:

```bash
python -m pytest tests -q
```

Benchmark:

```bash
python -m coldchain.evaluate.experiment --sizes 8,12,16,20 --seeds 5
```

## What is actually novel here

The QUBO routing literature (Drexler 2023; Weinberg et al. 2023; Cattelan & Yarkoni
2024) solves generic vehicle routing and ignores perishability. The cold-chain
routing literature (Tsang et al. 2025; Hou et al. 2025; Zheng et al. 2025) models
spoilage carefully but solves with classical heuristics. This project joins them.

The join happens in one term:

```
H_spoilage = c_spoil * sum_{i,k,t}  urgency[i] * tau[t] * x[i,k,t]
```

Each shipment's urgency multiplies the expected elapsed time at the stop position it
is assigned to, so an annealer that pushes a perishable load into a late slot pays
for it in energy. The term is **linear**, so spoilage awareness costs zero extra
binary variables — which matters, because variable count is what limits annealing
quality, and a formulation that bought spoilage awareness with extra qubits would be
unusable at any interesting size.

## Temperature is a constraint, not just a cost

A compartment has one thermostat, and permitted carriage bands do not all overlap.
Bananas suffer chilling injury below about 12 °C; meat needs −1 to 4 °C; pharma is
destroyed on either side of 2–8 °C. **No route ordering rescues a load that should
never have been built**, so this is a hard constraint, not a penalty:

```
P_thermal = W * sum over incompatible (i,j), all k, all t, t'   x[i,k,t] * x[j,k,t']
```

Compatibility is a property of the *set* assigned to a vehicle, independent of visit
order — so the penalty runs over position pairs and adds no variables. The classical
baselines get the same constraint (`VehicleVar(i) != VehicleVar(j)`); letting
OR-Tools build illegal loads it was never told about would make the comparison
meaningless.

Cold damage is modelled as its own term rather than folded into the Q10 curve.
Treating cold as merely "slower spoilage" would teach the optimizer that the coldest
truck is always safest, which is the exact mistake the constraint exists to prevent.

In practice both solvers converge on the same real-world answer: bananas get their
own truck at 12 °C.

## Deciding *when* to re-plan

A disruption is not a trigger. Re-planning constantly costs the crews' trust, so
`control/monitor.py` compares the plan's projected outcome against what was promised
at dispatch and returns `none` / `watch` / `act` with reasons in operational units:

> Re-plan recommended
> · projected spoilage up 22.5 points (8.8% to 31.3%)
> · projected cost up 113.6%
> · 6 urgent shipments now projected to miss: [3, 6, 11, 13, 15, 16]
> · 6 stops can no longer be reached

Thresholds (`Thresholds`) are stated in money, percentage points of cargo, and hours
late — things a depot manager can argue with — not solver quantities. Refrigeration
failure typically reads `none`: it raises box temperature, but no re-route recovers
it, so alerting would be noise.

## How it works

```
weather API + order book + fleet
        |
        v
kinetic decay model  ->  urgency score per shipment
        |
        v
QUBO: travel + urgency-weighted lateness + capacity/visit/window penalties
        |
        v
simulated annealing (neal)  ->  decode  ->  repair  ->  routes
        |
        v
exact forward simulation  ->  spoilage %, cost, on-time %, runtime
        ^                                  |
        |                                  v
   re-plan (warm start)  <----------  disruption
```

| Layer | Module | Job |
|---|---|---|
| Data | `data/solomon.py`, `data/weather.py`, `data/disruption.py` | Instances, live ambient temperature, disruption events |
| Prediction | `predict/decay.py`, `predict/urgency.py` | Q10 kinetics, chilling injury, thermal model, urgency scoring |
| Optimization | `optimize/encoding.py`, `qubo.py`, `solve.py` | Encoding, BQM construction, annealing, repair |
| Baseline | `optimize/baseline.py` | OR-Tools VRPTW, cost-only and spoilage-aware |
| Control | `control/monitor.py` | Decides when the plan on the road is no longer worth following |
| Evaluation | `evaluate/metrics.py`, `experiment.py` | Exact simulation, shared metrics, benchmark matrix |
| Interface | `api/server.py`, `web/index.html` | Dispatch console |

### Two things worth knowing about the design

**Nothing is scored by QUBO energy.** Energy is an optimizer-internal proxy built on
estimated arrival times. Every reported number — for the QUBO and for the classical
baselines alike — comes from `evaluate.metrics.simulate`, which walks each route with
real travel times, waiting, door openings and thermal decay. One function judges all
solvers, or the comparison would be meaningless.

**The elapsed-time estimate is measured, not assumed.** `tau[t]`, the expected
elapsed time at stop position `t`, is the formulation's weakest point. So `solve()`
runs it as a self-consistency loop: solve with the a-priori estimate, simulate the
result exactly, replace `tau` with the observed mean arrival per position, rebuild
and re-solve warm-started. This is worth roughly 15% on total cost.

## Honest results

From `results/benchmark.csv` — 24 instances, R and C classes, 3 seeds each,
medians. Regenerate with the command above.

**Cost gap, QUBO vs the better classical baseline** (negative means QUBO cheaper):

| n | median | best | worst |
|---|---|---|---|
| 8 | +0.7% | −0.6% | +2.0% |
| 12 | +5.5% | +0.5% | +6.1% |
| 16 | +7.4% | −1.7% | +16.4% |
| 20 | +5.7% | +5.0% | +22.1% |

**The QUBO does not beat OR-Tools, and the gap widens with instance size.** This is
the expected result and it matches what the QUBO routing literature reports —
Drexler (2023) finds the same degradation, for the same reason: the variable count
grows as `n × vehicles × positions`, and annealing quality falls with it. What the
formulation buys is speed (0.5–4.4 s against a 5 s classical budget) and a spoilage
term that costs no extra variables.

Where the system does win is **disruption response**, which is the capability the
classical baselines do not have at all:

| Event | Plan held | Re-planned | Improved in | Median re-plan |
|---|---|---|---|---|
| Vehicle breakdown | 2546 | 1667 | 16 of 24 | 1.04 s |
| Traffic surge | 1392 | 1364 | 6 of 24 | 1.71 s |

For milder disruptions the re-solve usually finds nothing better than the plan
already running and keeps it. That is the correct answer, and it is reported as such
rather than dressed up as a response.

One caveat visible in the table: the feasible count falls at larger `n` for *every*
solver, including both classical baselines — generated instances get tight enough
that some route overruns the working day. That is instance difficulty, not solver
failure, but it means feasibility rates at n ≥ 16 should not be read as a solver
comparison.

Known limitations, all disclosed in code comments and in the design spec:

- Time windows are **soft** in the QUBO (exact arrival times would need
  binary-expanded time variables — the failure mode Drexler reports). They are
  evaluated exactly afterwards.
- The depot return leg is charged at the last encoded position, slightly
  over-charging vehicles that use fewer stops.
- Instances are generated in Solomon's style by default. Drop real Solomon `.txt`
  files into `data/` and the loader uses them with no code change.
- Spoilage kinetics and carriage bands use typical literature/practice ranges per
  product class, not values from one sourced study. They live in `config.py` for
  exactly that reason.
- The compartment is single-zone. Multi-temperature trailers with bulkheads would
  relax the co-loading constraint and are not modelled.
- Vehicle positions are simulated, not streamed. The monitor is polled through
  `/api/monitor`; a live deployment would drive the same call from drivers' phone
  GPS instead of from a button.

## Inputs are operational, not academic

The console asks what a depot manager knows: depot city, shift start and length,
orders, product mix, trucks and pallet capacity, and whether to pull the live
forecast. Solver settings are stated as a **priority** (cost / balanced / freshness)
and a **planning time** (quick / standard / thorough); the mapping to annealing
parameters lives in `api/server.py`.

Shift start is a physical input, not a label. The same round dispatched at 05:00 and
at 13:00 in Karachi delivers measurably different quality, because every door opening
admits a share of the box-to-ambient temperature gap.

## Stack

Python 3.12 · `dimod` + `dwave-neal` (local annealing, no cloud account) · `ortools`
· FastAPI · Leaflet · Open-Meteo. Swapping in D-Wave Leap changes one function,
`optimize/solve.py::_sampler`; the formulation is unchanged.
