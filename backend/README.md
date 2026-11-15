# Backend

FastAPI service that plans the day's refrigerated deliveries, keeps track of freshness, and works out recovery options when a truck has a problem.
Every method comes from the project paper (*Quantum-Inspired Dynamic Cold-Chain Optimization*, revision 2); the section is named in each file.

```
pip install -r requirements.txt
uvicorn app.main:app --reload          # http://localhost:8000, interactive docs at /docs
pytest                                  # 15 tests, offline
```

## How it works

| Step | File | Method |
|---|---|---|
| Which truck a product needs, what may share a truck | `catalogue.py` + `data/products.json`, `data/rules.json` | Frozen if kept at −15 °C or colder, cool if it must stay at 10 °C or warmer, else chilled. Temperature ranges must overlap; kinds in `rules.json` are kept apart; ripening fruit is kept away from leafy produce. |
| Freshness | `quality.py` | First-order decay with Arrhenius temperature dependence, Ea/R = 8000 K. Shelf life is the time to fall to 70% (the acceptance level). After a cooling failure the cargo warms towards the outside temperature (time constant 6 h). |
| Where places are, how long driving takes | `geo.py` | Known Bengaluru areas (`data/localities.json`), then OpenStreetMap Nominatim. OSRM driving times × the paper's Google traffic ratios by time of day (`data/traffic_factors.json`: before 08:30 ×1.66, until 14:30 ×2.53, later ×2.89). Offline: straight-line distance × 1.35 at 35 km/h. |
| Weather | `geo.py` | Open-Meteo forecast; offline, the typical day for the month from the 2025 archive (`data/typical_weather.json`). |
| The morning plan | `planner.py`, `vrp.py` | Vehicle routing with time windows in OR-Tools: path-cheapest-arc start, guided local search. Truck types as allowed-vehicle sets, incompatible deliveries on different trucks, capacity in crate-equivalents, soft delivery windows (₹20 per late minute), ₹40 per km, and each stop's arrival time weighted by how fast its goods lose value. A delivery mixing frozen and chilled goods becomes one stop per truck type. A small charge on the longest route (`BALANCE_PER_MINUTE`) spreads work across trucks; set it to 0 for the paper's pure objective. |
| Arrival times, freshness, cost | `planner.schedule` | One function works out every route: the morning plan, the live view and every recovery option. That keeps all figures comparable. |
| What the screens show now | `live.py` | Stops done (from the driver's records), next, waiting; where each truck is along its road path; cargo temperature. |
| Recovery options | `replan.py` | Breakdown: wait for repair (4 h), spare truck in the planned order, spare truck with a new order. Cooling failure: carry on, re-order fastest-spoiling first, or spare truck. Traffic: keep or re-order. Each option's cost includes the value of freshness lost; the cheapest is suggested, and the note says when the difference is small (as the paper found for re-sequencing). |
| Storage | `store.py` | One SQLite file (`data/coldchain.db`): records as JSON validated by `models.py`, plus a cache of map lookups and road shapes. |

## Rules for the day

- The plan is rebuilt by itself when orders or trucks change, as long as nothing has happened yet today (no loading, deliveries or problems).
- Once trucks are out, a change only marks the plan out of date. The office presses "Make a new plan" (`POST /plan/rebuild`), which plans the day again from the dispatch time and clears what was recorded today.
- A stop counts as done when the driver confirms the delivery.
- All trucks start and end at the depot. The pick-up place on an order is stored and shown but not yet used for routing.

## Demo data and the clock

| Setting | Default | Meaning |
|---|---|---|
| `SEED_DEMO_DATA` | `1` | On first start with an empty database, add the demo trucks, orders, deliveries before 08:42 and a breakdown of C-03 at 08:31. `0` starts empty. |
| `DEMO_CLOCK` | `08:42` | The time the screens show. Empty (`DEMO_CLOCK=`) uses the real time in India. |
| `USE_ONLINE_SERVICES` | `1` | `0` uses only the offline estimates (tests do this). |
| `COLDCHAIN_DB` | `data/coldchain.db` | Delete the file to start again. |

All other numbers (costs, depot, dispatch time, service and transfer minutes, repair time, freshness thresholds, solver time) are in `app/config.py`, each overridable with an environment variable of the same name.

## Keeping the frontend in step

`models.py` is the only place data shapes are written. After changing it, run `npm run gen:api` in `frontend/`; that exports the API description (`export_openapi.py`) and regenerates `frontend/src/api/schema.ts`. The frontend build then shows anything that needs updating.

## Endpoints

| | |
|---|---|
| `GET /meta`, `GET/POST /products`, `POST /check` | Units, kinds, truck types; the product list; truck type, keep-apart list and clashes for the order form |
| `GET/POST /orders`, `DELETE /orders/{id}` | Orders |
| `GET/POST /trucks`, `POST /trucks/{id}/available` | Trucks |
| `GET /plan`, `POST /plan/rebuild` | The day's plan as it stands now |
| `GET /problems`, `POST /problems/{id}/choose` | Problems and their options |
| `GET /summary` | End of day |
| `GET /driver/{truck}/route`, `GET /driver/{truck}/doors` | The driver's route and door openings |
| `POST /driver/{truck}/loading`, `/deliveries`, `/problems` | What the driver records |
