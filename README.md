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
| Prediction | `predict/decay.py`, `predict/urgency.py` | Q10 kinetics, thermal model, urgency scoring |
| Optimization | `optimize/encoding.py`, `qubo.py`, `solve.py` | Encoding, BQM construction, annealing, repair |
| Baseline | `optimize/baseline.py` | OR-Tools VRPTW, cost-only and spoilage-aware |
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

Numbers come from `results/benchmark.csv`; regenerate with the command above.

- On small instances (n ≤ 12) the QUBO trails OR-Tools by a few percent while
  planning in a fraction of the time.
- The gap narrows as instances grow, and the crossover point is reported as a
  finding rather than hidden.
- Re-planning after a **vehicle breakdown** is where the system clearly wins:
  spoilage drops by more than half in under a second, warm-started from the plan
  already on the road.
- For milder disruptions the re-solve usually finds nothing better than the plan
  already running, and keeps it. That is the correct answer, and it is reported as
  such rather than dressed up as a response.

Known limitations, all disclosed in code comments and in the design spec:

- Time windows are **soft** in the QUBO (exact arrival times would need
  binary-expanded time variables — the failure mode Drexler reports). They are
  evaluated exactly afterwards.
- The depot return leg is charged at the last encoded position, slightly
  over-charging vehicles that use fewer stops.
- Instances are generated in Solomon's style by default. Drop real Solomon `.txt`
  files into `data/` and the loader uses them with no code change.
- Spoilage kinetics use typical literature ranges per product class, not values
  from one sourced study. They live in `config.py` for exactly that reason.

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
