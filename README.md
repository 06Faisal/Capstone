# Cold-Chain Console

Plans refrigerated deliveries for a city depot, tracks how fresh each product stays, and helps the office decide what to do when something goes wrong on the road.
Built for the capstone *Quantum-Inspired Dynamic Cold-Chain Optimization System for Perishable Goods Logistics* (Alliance University).

```
backend/    Python: FastAPI + Google OR-Tools. Planning, freshness, re-planning, data.   → backend/README.md
frontend/   React + TypeScript (Vite). The office app and the driver phone app.
```

The backend is the single source of truth: products, the rules about what may travel together, units, truck types, the plan and everything recorded during the day.
The frontend only shows it, and its data types are generated from the backend, so the two cannot drift apart.

## Run it

You need Python 3.10+ and Node.js 18+ (both free).

```
# terminal 1: backend on http://localhost:8000  (API docs at /docs)
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows;  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload

# terminal 2: frontend on http://localhost:5173
cd frontend
npm install
npm run dev
```

- Office app: http://localhost:5173/
- Driver app: http://localhost:5173/driver (open on a phone, or narrow the window). Pick the truck on the Truck tab, or add `?truck=C-04` to the address.

The first start fills in a demo morning in Bengaluru (26 deliveries, 6 trucks and a spare, a breakdown at 08:31), and the screens show the day at 08:42.
See "Demo data and the clock" in `backend/README.md` to switch to real time or start empty.

## Tests

```
cd backend && pytest          # planning rules, freshness model, every endpoint (runs offline)
cd frontend && npm test       # formatting and CSV upload
cd frontend && npm run build  # type-checks everything against the backend's types
```

## Where things live (frontend)

```
frontend/src/
  theme/tokens.css      ALL colours, fonts, corner sizes. Change the look here.
  theme/global.css      base styles and small layout helpers (.stack, .row, .split …)
  components/           building blocks every screen uses
    ui.tsx / ui.css        Button, Card, Badge, Stat, Field, Notice, Segmented, QuantityStepper …
    MapView.tsx            the map (Leaflet + free OpenStreetMap)
    DoorTimer.tsx          the door-open clock
    ThemePicker.tsx        the four dots that switch colour template
  layout/               OfficeLayout (side menu: MENU list) and DriverLayout (phone frame: TABS list)
  pages/office/         one file per office screen
  pages/driver/         one file per driver screen
  api/
    schema.ts             GENERATED from the backend. Do not edit.
    types.ts              short names for the generated types
    client.ts             everything the screens can ask the backend for
    index.ts              one line per endpoint
  lib/                  small helpers: formatting, loading data, door timer, CSV upload, the phone's truck
  App.tsx               the list of screens and their addresses
```

Screens never contain colours, never call `fetch` directly, and never repeat a button's styling.

## How to change common things

| I want to… | Do this |
|---|---|
| Change a colour, font or corner roundness | `frontend/src/theme/tokens.css`. Every screen follows. |
| Add a colour template | Copy a block at the bottom of `tokens.css`, rename it, add the name to `THEMES` in `src/lib/theme.ts`. |
| Make motion faster, slower or off | `--speed` in `tokens.css` (1 normal, 0.5 twice as fast, 0 off). |
| Reword text on a screen | That screen's file in `frontend/src/pages/…`. |
| Add a screen | New file in `pages/office/`, a `<Route>` in `App.tsx`, a line in `MENU` in `OfficeLayout.tsx`. |
| Add or change a product, shelf life or temperature | `backend/data/products.json`. Products typed in an order are saved by the backend automatically. |
| Change what may travel together | `backend/data/rules.json`. Temperature clashes and ripening-fruit gas are checked from each product's data. |
| Add a unit or a kind of product | `Unit` / `Category` in `backend/app/models.py`, its truck space in `LOAD_PER_UNIT` in `backend/app/config.py`, then `npm run gen:api` in `frontend/`. |
| Change costs, depot, dispatch time, freshness thresholds | `backend/app/config.py` (or the environment variable of the same name). |
| Add or change an endpoint | `backend/app/main.py` and `models.py`, then `npm run gen:api` and a line in `frontend/src/api/index.ts` + `client.ts`. |
| Change the door-open targets | `UNLOADING_TARGET_MINUTES` in `pages/driver/UnloadPage.tsx`, `LOADING_TARGET_MINUTES` in `pages/driver/LoadPage.tsx`. |
| Change the problems a driver can report | `KINDS` in `pages/driver/HelpPage.tsx` (and `ProblemKind` in `models.py`). |
| Use a different map style | `TILE_URL` and `ATTRIBUTION` in `src/components/MapView.tsx`. |

Upload a list of orders on the Orders screen with a CSV file (save an Excel sheet as CSV) with the columns
`shop, drop, product, quantity, unit, deliver_from, deliver_until, packed_on`. One row per product; rows with the same shop, drop and times become one delivery.

## Free services used

OpenStreetMap map tiles, OSRM road routing and Nominatim address search (all public, free; fine for development and a demo, and each has a fallback in the backend),
and Open-Meteo weather. For daily use by many people, use providers with a free tier or host them yourself.

## Other files

- `Literature_Review.docx`, `doc_1.docx`: project documents.
- The earlier Python prototype (QUBO solver, fixed demo cities) was replaced by `backend/`. It is kept in the git history before this commit.
