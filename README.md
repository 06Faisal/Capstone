# Cold-Chain Console — web app (frontend)

The office app (dispatcher) and the driver phone app, in one React project.
It runs today on built-in sample data; connecting your FastAPI backend is a one-line switch.

## Run it

You need Node.js 18 or newer (free, from nodejs.org).

```
npm install        # once
npm run dev        # start; open the address it prints (http://localhost:5173)
```

- Office app: `http://localhost:5173/`
- Driver app: `http://localhost:5173/driver` (open it on a phone, or narrow the browser window)

Other commands: `npm run build` (checks types and makes the production files in `dist/`), `npm test` (runs the tests).

## Where things live

```
src/
  theme/tokens.css      ← ALL colours, fonts, corner sizes. Change the look here.
  theme/global.css      ← base styles and small layout helpers (.stack, .row, .split …)
  components/           ← building blocks every screen uses
    ui.tsx / ui.css        Button, Card, Badge, Stat, Field, Notice, Segmented, QuantityStepper …
    MapView.tsx            the live map (Leaflet + free OpenStreetMap)
    DoorTimer.tsx          the door-open clock
    ThemePicker.tsx        the four dots that switch colour template
    CountUp.tsx            numbers that count up, bars that fill
    Icon.tsx               the icons
  layout/
    OfficeLayout.tsx      side menu + top strip (the MENU list is at the top of the file)
    DriverLayout.tsx      phone frame + bottom tabs (the TABS list is at the top of the file)
  pages/office/         ← one file per office screen
  pages/driver/         ← one file per driver screen
  api/
    types.ts              the shape of every piece of data
    client.ts             the list of everything the screens can ask for
    sample/               sample data (products.ts, data.ts, routes.json)
    http.ts               the same list, calling your real backend
    index.ts              picks sample or real
  lib/                  ← small helpers: formatting, data loading, door timer
  App.tsx               ← the list of screens and their addresses
```

Screens never contain colours, never fetch data directly, and never repeat a button's styling.
That is what keeps changes small.

## How to change common things

| I want to… | Do this |
|---|---|
| Change a colour, font or corner roundness | Edit the value in `src/theme/tokens.css`. Every screen follows. |
| Add or change a colour template | Each template is one block at the bottom of `src/theme/tokens.css`. Copy a block, rename it, change the values, then add its name to `THEMES` in `src/lib/theme.ts`. |
| Make all motion faster, slower or off | Change `--speed` in `src/theme/tokens.css` (1 = normal, 0.5 = twice as fast, 0 = off). The animations themselves are at the bottom of `src/theme/global.css`. |
| Change how all buttons / cards / badges look | Edit `src/components/ui.css`. |
| Reword text on a screen | Open that screen's file in `src/pages/…` and edit the text. |
| Add a menu item and screen | Create `src/pages/office/NewPage.tsx`, add a `<Route>` in `src/App.tsx`, add a line to `MENU` in `src/layout/OfficeLayout.tsx`. |
| Add a product or change a shelf life | Edit `src/api/sample/products.ts` (later: your backend's product table). Products typed in an order are also saved there automatically. |
| Add a unit (e.g. grams) or a kind of product | Add it to `UNITS` or `CATEGORIES` in `src/api/types.ts`. |
| Change what may travel together | Edit `KEEP_APART` in `src/lib/compatibility.ts`. Temperature clashes and fruit gas are checked automatically. |
| Change the door-open limits | `UNLOADING_TARGET_MINUTES` in `pages/driver/UnloadPage.tsx`, `LOADING_TARGET_MINUTES` in `pages/driver/LoadPage.tsx`. |
| Change the problems a driver can report | Edit the `KINDS` list in `pages/driver/HelpPage.tsx`. |
| Use a different map style | Change `TILE_URL` and `ATTRIBUTION` in `src/components/MapView.tsx`. |
| Add an icon | Add its path to the list in `src/components/Icon.tsx`. |

## Connecting the real backend

1. Copy `.env.example` to `.env` and set `VITE_API=http` and `VITE_API_URL` to your FastAPI address.
2. Build the endpoints listed in `src/api/http.ts`. Each must return the shapes in `src/api/types.ts`.

No screen needs to change. Until an endpoint exists, keep `VITE_API=sample`.

| Endpoint | Used by |
|---|---|
| `GET /products`, `GET/POST /orders`, `DELETE /orders/{id}` | Orders |
| `GET/POST /trucks`, `POST /trucks/{id}/available` | Trucks |
| `GET /plan` | Home, Today's plan, On the road |
| `GET /problems`, `POST /problems/{id}/choose` | Problems |
| `GET /summary` | End of day |
| `GET /driver/{truck}/route`, `GET /driver/{truck}/doors` | Driver app |
| `POST /driver/{truck}/loading`, `/deliveries`, `/problems` | Driver app |

## What is sample and what is real

- Real: the map (OpenStreetMap tiles, free, needs internet) and the route lines (computed once with the free OSRM service from the Bengaluru locality coordinates).
- Sample: orders, shops, addresses, quantities, times, costs, temperatures, the breakdown, shelf lives.
- Not built yet: login, file upload of an order list, picking a drop location on the map, a signature pad, live truck positions.

OpenStreetMap's public tile server is fine for development and a demo. For daily use by many people, switch `TILE_URL` to a provider with a free tier or host tiles yourself.

## Other files in this repository

- `Literature_Review.docx`, `doc_1.docx`: project documents.
- `docs/`: earlier design notes and plans.
- The earlier Python version of the app (FastAPI backend, QUBO solver, tests) is kept in the branch `old-python-version`.
