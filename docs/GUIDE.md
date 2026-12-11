# Cold-Chain Console: full guide

The detailed reference: every screen, sign-in and accounts, settings, putting it online and how the planning works. For a quick start, see the [README](../README.md).

A web app for delivering chilled and frozen goods (milk, fish, fruit, vaccines and more) from a depot to shops, pharmacies and hospitals.

It plans which truck goes where and in what order, keeps products that must not travel together apart, estimates how fresh each delivery will be on arrival, flags risky trips, and tells you what to do when a truck breaks down, gets stuck in traffic or its cooling fails.

There are two parts:

- **Office app**, for the person planning the day.
- **Driver app**, for each driver's phone.

## Using the office app

1. **Trucks.** Add your trucks: a name or number, the type (chilled, cool or frozen), how many crates it holds and the driver. A truck kept at another depot gets that depot's address; it starts and ends its day there. Switch off any truck that is not working today. **Edit** changes a truck's type, size, driver or depot later; a truck out with goods on board cannot be changed until it is back.
2. **Orders.** Add each delivery: the shop, its address, what to deliver and how much, and the hours the shop accepts deliveries. If the goods are not at a depot, choose "Another address" for the pick-up: the truck that delivers them collects them there first. Give the supplier's **collection hours** too if they only hand goods over at certain times. Start typing a product name and its storage temperature and half-life (how long until it has lost half its freshness) fill in. New products are remembered. You can also upload a list as a CSV file (see below).
   **Deliver on** is today unless you choose a later day (up to 30 days ahead). Orders for a later day wait under **Later days** on the Orders screen and are planned on their day. An order whose day passed without it being delivered is marked **Carried over** and planned today.
3. **Plan.** The app plans the routes by itself. Check them; any order it could not fit is listed with the reason. Each delivery shows its expected freshness on arrival and its **risk**: hours on the road × how fast the goods spoil. At 2% or more it is marked **Risky trip**.
4. **Live map.** See every truck on the map, which deliveries are done, and the temperatures each driver has entered.
5. **Problems.** When a driver reports a breakdown, a cooling failure or heavy traffic, the app compares the choices (wait, send the spare truck, change the order) and suggests the cheapest.
6. **Day report.** A summary of what was delivered, on time and fresh, and what it cost.
7. **History.** Every finished day: each delivery with what was handed over, who received it and their signature, what was left over and the problems of the day. Searchable by shop, product, truck, driver or receiver, and by date (**Up to**). Ten days are shown at a time; **Show older days** loads more. **Deliveries CSV** and **Temperatures CSV** download a day's records for audits or a spreadsheet.
8. **Users** (admins only). Everyone's account, and the **activity log**: who changed what and when, every sign-in and every refused sign-in.

When later days have orders, the Plan screen shows a **Day** choice. A later day shows a **draft plan** from the orders entered for it so far, to check in advance that they fit your trucks. The draft is not saved and drivers do not see it; every truck counts as available. The real plan is made on the day with that day's orders, trucks and traffic.

Each order in the list has a **Check on map** link showing where the app found its address. If the place is wrong, add the area or town to the address.

When adding a truck you can mark it as a **spare**: it stays at its depot and is used only when another truck has a problem.

## Using the driver app

Open the link the office sends and sign in with the truck number and code (see Signing in). The phone then shows only that truck.

- **Stops**: where to go next, exactly what to unload there, and how much. A **Collect for …** stop is where goods are taken on board for a later shop; the app counts what was collected and who handed it over.
- **I have arrived**: a timer runs while the doors are open, to keep the cargo cold. Confirm what was handed over and who received it.
- **Be at the place**: loading, collecting and delivering open only when the phone's GPS shows the truck at the depot or shop (within `ARRIVE_WITHIN_M`, 500 m by default, plus the phone's own GPS error). Elsewhere the screen says how far away it is. If it really has to happen there (GPS not working, the shop's place on the map is off, goods handed over at the next gate), the driver presses **Ask the office to allow it here** and writes why. The office sees the request at the top of **Problems** (with a sound, if alerts are on) and allows or refuses it; an allowed request is used once, for that stop, and is noted in the day report. The server checks this too, whatever the phone shows. `ARRIVE_WITHIN_M=0` switches the check off.
- **Truck**: enter the temperature shown on the truck's display. Freshness is worked out from it; if it is warmer than the goods on board accept, the office gets a cooling problem with options straight away. Also shows how long the doors have been open today.
- **Map**: the route, with a button to open directions in Google Maps.
- **Report**: report a breakdown, a cooling problem, traffic or a delivery that could not be made. The office sees it straight away.
- **No signal**: everything still works. Loading, deliveries, temperatures and reports are kept on the phone and sent by themselves, in order and with the time they happened, as soon as there is signal. A bar at the top lists what is waiting. The app also opens without signal, with the route as last loaded.

## Uploading orders from a spreadsheet

Save the sheet as CSV with these columns in the first row:

```
shop, drop, product, quantity, unit, deliver_from, deliver_until, packed_on
```

Put one product on each row. Rows with the same shop, address, times and day become one delivery. An optional `deliver_on` column (`2026-11-24`) sets the day; empty means today. Times look like `08:00`. `unit` and `packed_on` may be left empty. Products must already be in the product list (add a new one once with the form). Optional columns: `pickup`, the address to collect the goods from when they are not at the depot, and `collect_from` / `collect_until`, the hours they can be collected there. Any number of rows can be uploaded; they are sent ten at a time.

## Signing in

**Office:** everyone has their own username and password.

1. The first time, sign in as **`owner`** with the site password (`APP_PASSWORD`). The owner is always an admin.
2. On **Users**, add an account for each person: their name, a username, a first password (press **Suggest** for one) and their access:
   - **Admin**: everything, including accounts and the activity log.
   - **Dispatcher**: the day's work (orders, trucks, the plan, problems, drivers' codes), but not accounts.
   - **Viewer**: can see every screen but cannot change anything.
3. Each person changes their first password under their name at the top right (**Your account**). Passwords need 12 characters or more.

An office sign-in lasts one working day (`OFFICE_SESSION_HOURS`, 12 hours); a driver's phone stays signed in for a week so it keeps working without signal. **Sign out** ends the sign-in on the server too, so a copy of it left on a shared computer no longer works. A change of access counts at once. **Switch off** or **Remove** signs the person out straight away, and **New password** signs them out on every device. Anyone can use **Sign out on every device** on their own account, for example when a laptop is lost. Admins cannot switch off or remove their own account, so the office can never lock itself out. The server keeps only a salted hash of each password.

Every change made in the office is written to the activity log under the name of the person who made it. Passwords and codes are never written to the log. The log is kept for `AUDIT_KEEP_DAYS` (365 days by default). When there are 5 or more refused sign-ins in 24 hours (`REFUSED_SIGN_IN_ALERT`), admins see a warning at the top of every screen.

**Problem alerts:** under **Your account**, **Turn alerts on** makes that computer play a sound and show a notification as soon as a driver reports a problem, also when the app is in another tab. The Problems count in the menu updates by itself every 20 seconds.

**Drivers:** each driver has their own sign-in, and their phone sees only their own truck.

1. **Easiest, no code:** the driver opens the driver site, types the truck number and presses **Ask the office to let me in**. The phone shows a four-digit number. Every office screen shows the request at the top, with the same number, and **Let in** / **Refuse**. Not sure it is your driver? Call them and ask for the number. The number only tells requests apart: a phone gets in only when the office lets it in, and only that phone can collect the answer. If several phones ask for one truck at once, the office is warned, and they never show the same number. Unanswered requests run out after 5 minutes (`DRIVER_CODE_MINUTES`).
2. **Or a link:** on **Trucks**, press **Make code** next to the truck, then **Send on WhatsApp**. One tap on the link signs the phone in. The code (like `K7MP-3QXA`) can also be read out and typed under **I have a code from the office**; small letters, spaces and a missing dash are all fine. A code works **once**, within 5 minutes; an unused one shows as "Code waiting until …" on the truck.
3. From then on the phone shows only that truck's route. The server refuses everything else from it: orders, the plan, other trucks, problems, history, signatures and every office change. The phone stays signed in for a week, also without signal.

A phone the office lets in joins any phone already signed in for that truck. **New code** signs the old phone out straight away, for example when a phone is lost or another driver takes the truck. **Stop** ends the truck's sign-in, and removing a truck ends it too. The server keeps only a salted hash of each code, so even someone with a copy of the database cannot read them.

Office staff can also sign in to the driver site with their own account, to see any truck.

After five wrong passwords or codes from one place, sign-in from there is paused for 15 minutes. Once signed in, request limits count per person (or per truck), so a whole office behind one internet connection, or drivers on the same mobile network, never use up each other's requests. Wrong tries from elsewhere never stop you signing in, so use long passwords (12 characters or more).

On a phone, a driver's changes still waiting for signal are never sent under another truck's sign-in. If a driver signs out before they are sent, they stay on the phone and go out when that truck signs in again; the phone asks before signing out.

## What may be entered

The app refuses values that cannot be right, and says why:

- A truck holds between 1 and 5,000 crates. Its name is up to 20 letters, digits, spaces, dots or dashes.
- A quantity is above 0 and at most 100,000.
- Storage temperatures are between −90 and 40 °C.
- A product's half-life is at least 1 hour and at most 5 years.
- A day holds at most 300 orders, and the fleet at most 60 trucks. Orders can be entered up to 30 days ahead (`MAX_DAYS_AHEAD`).

## Running it on your own computer

You need Python 3.10 or newer and Node.js 20.19 or newer.

```
cd backend
pip install -r requirements.txt
uvicorn app.main:app

cd frontend          (in a second window)
npm install
npm run dev
```

Then open http://localhost:5173. On your own computer no password is asked for unless you set one (see below).

Tests:

- `python -m pytest -q` in `backend`: the whole day (planning, problems, history, security). `tests/test_units.py` alone checks the freshness formulas, the day's clock and the route solver in a few seconds. With `TEST_DATABASE_URL` set to an empty Postgres database, the tests run on Postgres instead (they empty it each time).
- `npm test` in `frontend`.
- In a real browser (`e2e/`): a driver's day (`test_driver_day.py`: the driver signs in on a phone-sized screen, loads the truck and delivers both stops with a signature) and an office day (`test_office_day.py`: accounts for a dispatcher and a viewer, a truck, orders for today and a later day, today's plan and the draft, and what a viewer may not do). Build both sites first:

  ```
  pip install -r e2e/requirements.txt && python -m playwright install chromium
  cd frontend && VITE_APP=driver npx vite build --outDir dist-driver && VITE_APP=office npx vite build && cd ..
  python -m pytest -q e2e
  ```
- **The AI check** (Gemini's answers about new products, which decide what may share a truck): see [evals/README.md](../evals/README.md). It needs a Gemini key, so it is run by hand, not on every push.

GitHub runs all of them for every pull request, the backend tests on both SQLite and Postgres. It also lints the Python code (`ruff check .`) and checks every Python and JavaScript package for known vulnerabilities (`pip-audit`, `npm audit`). Once a week, Dependabot opens a single pull request with every package that has a new version or a security fix; CI tests it before it is merged.

## Putting it online

The repository is set up for Vercel with a Postgres database. Set these in the project's environment variables:

| Name | Needed | What it is |
|---|---|---|
| `APP_PASSWORD` | Yes | The owner's password (username `owner`, always an admin), used to set up everyone else's account. Without it the online site refuses every request. Use 12 characters or more. |
| `SESSION_SECRET` | Recommended | A long random value that signs the sign-in cookie, for example from `python -c "import secrets; print(secrets.token_hex(32))"`. Changing it signs everyone out. |
| `DATABASE_URL` | Yes | The Postgres database. Vercel sets this when you add a Neon database. |
| `GOOGLE_MAPS_SERVER_KEY` | No | A Google Maps Platform key with the Routes API enabled, for live traffic. See below. |
| `GOOGLE_MONTHLY_ELEMENTS` | No | The most Google traffic lookups the app may make in a month. Default 4500. |
| `VITE_OFFICE_PHONE` | No | The office phone number, for the driver's "Call the office" button, for example `+918012345678`. |
| `MAX_WORK_HOURS`, `MAX_SPREAD_HOURS` | No | A driver's day: hours of work (default 8) and hours from leaving to coming back (default 12), as in the Motor Transport Workers Act. |
| `DAY_STARTS_AT` | No | When one operating day ends and the next begins. Default `04:00`, so a night shift until 03:59 belongs to the evening it started. |
| `SENTRY_DSN` | No | A Sentry project's address, to be told about server errors (Sentry's free plan is enough). |
| `HISTORY_KEEP_DAYS` | No | How long finished days, with receivers' names and signatures, are kept. Default 365; 0 keeps them forever. |
| `AUDIT_KEEP_DAYS` | No | How long the activity log is kept. Default 365; 0 keeps it forever. |
| `OFFICE_SESSION_HOURS`, `SESSION_HOURS` | No | How long an office sign-in lasts (default 12 hours) and a driver's phone (default a week). |
| `REFUSED_SIGN_IN_ALERT` | No | How many refused sign-ins in 24 hours make admins see a warning. Default 5. |

Never put a password or key in the code or in a file that is committed.

**Previews:** every pull request gets its own preview site. Unless the database is set to branch per preview, previews use the live database, so anything entered there is real. To give each preview its own copy: in Vercel, open **Storage**, the Neon database, **Projects**, and for this project tick **Preview** under creating a database branch for deployments.

## Traffic and weather

**Weather** is live without any setup. The outside temperature for the day comes from the Open-Meteo forecast for the depot and is fetched again every three hours. It decides how fast cargo warms when the doors are open or the cooling fails. If the forecast cannot be reached, a typical day for the month is used, and the Overview says so.

**Traffic** works in two ways:

- Without a Google key, road distances and driving times come from OpenStreetMap, slowed down by the usual traffic for the time of day in the depot's city (`backend/data/traffic_factors.json`; a city without its own values uses Bengaluru's until you add them). Days with more than 100 places are asked for in blocks.
- With `GOOGLE_MAPS_SERVER_KEY` set, the app asks Google once, when the day is planned, for the driving time between every pair of today's places in the traffic at that moment. Those times are kept for the day and replace the estimates.

Google charges for this after a free monthly allowance (5,000 lookups a month at the time of writing; a day with 25 deliveries uses 676). The app counts what it uses and stops at `GOOGLE_MONTHLY_ELEMENTS`, falling back to the usual-traffic estimate, so it cannot run up a bill on its own. In Google Cloud, restrict the key to the Routes API and set a daily quota as a second safeguard.

## Good to know

- Addresses are found with OpenStreetMap, first in the depot's city and then as typed, so an address in another town is found there. If the map cannot be reached, a known Bengaluru area named in the address is used. If an address cannot be found, the order is listed as not planned; add the area name (for example "Koramangala") to the address.
- The map, address search and weather use free public services and need an internet connection.
- Storage temperatures and half-lives in the built-in product list are typical values. Change them to match your own products.
- Trucks work like real reefers: a chilled truck can be set from 0 to 8 °C, a cool truck from 10 to 15 °C, a frozen truck to −15 °C or colder. For each trip the truck is set to the middle of what every product on board accepts, and a reading above the warmest temperature those goods accept (plus 1 °C; no margin for medicines) is reported as too warm. A product whose storage range no truck can be set to is left out of the plan, with the reason.
- Making a new plan during the day files what happened so far in the History. Goods already delivered are not planned again, even when only part of an order was delivered. Trucks already out with goods on board keep them and carry on from where they are; everything else is planned from the current time. Decide any open problem first. At midnight the finished day is filed the same way.
- Arrival times follow what really happens: a truck loaded late, or a delivery made late, moves the later arrival times with it.
- If a shop cannot take its goods, that stop moves to the end of the driver's list straight away, and the office chooses between trying again at the end and bringing the goods back.
- A temperature reading back within the limit after a cooling problem counts as the cooling working again (for example, when a reading was mistyped).
- On the server, a database (`DATABASE_URL`) is required; without it the API refuses requests rather than keeping the day in a temporary file.
- No route asks a driver for more than 8 hours of work, or more than 12 hours from leaving the depot to coming back. A delivery that does not fit is listed with the reason.
- Goods collected from another address are collected by the truck that delivers them, before it delivers them. A truck makes room for them by delivering first: what it carries never goes over what it holds at any point of the route.

## Night deliveries

Roads are empty at night, so trucks drive faster and burn less time and fuel in traffic, and shops are often happy to receive before they open. Give an order a window like `22:00` to `02:00`: the route leaves in the evening, just in time for its first stop, rather than at the morning dispatch time, and driving times use the night's lighter traffic.

The operating day runs from `DAY_STARTS_AT` (04:00) to 04:00 the next morning, so a delivery at 01:30 is part of the evening before it, appears after 23:00 in the plan, and is filed with that day. A window may run past midnight but not past 04:00. Drivers' hours limits apply the same way at night.

## Keeping it running

- **Health check:** `GET /api/health` answers `ok` only when the database answers too. Point a free uptime monitor (UptimeRobot, Better Stack) at it.
- **Logs:** each request is logged as one line of JSON with its time, path, status and duration, and a request id. The same id is sent back in the `X-Request-ID` header and shown in any error message ("reference …"), so a driver's screenshot of an error leads straight to its log line. With `SENTRY_DSN` set, server errors are also sent to Sentry.
- **Database changes:** the database records which changes it has had (`schema_version`). When the app starts it makes any new ones, in order, once; nothing needs to be run by hand after a deploy.
- **Repeated requests:** a phone that loses signal may send the same delivery twice. Each change carries an `Idempotency-Key`, and a second copy gets the first one's answer instead of being applied again.

## Code layout

- `backend/app/main.py`: the web API (routes, request ids, the activity log). `auth.py`: who is signed in (an office account or one truck's driver) and what each may reach. `service/`: what each endpoint does, one file per area: `orders`, `trucks`, `planning`, `driver`, `problems`, `history`, `users`.
- `backend/app/planner.py` and `vrp.py`: building the day's plan and the OR-Tools model. `quality.py`: freshness. `geo.py`: addresses, roads and traffic. `store.py`: the database and its changes.
- `frontend/src/pages/office` and `pages/driver`: the two sites' screens; `lib/`: shared logic (CSV, the phone's outbox, formatting), each with its tests.

## How it works

| Part | Method |
|---|---|
| Truck assignment and route order | Google OR-Tools routing solver (vehicle routing with time windows, pick-up and delivery pairs and several depots), solved together: path-cheapest-arc start, then guided local search. Truck space along the route, chilled/cool/frozen type, keep-apart rules, drivers' working hours and soft delivery times are constraints. |
| Cost | Distance, minutes late and the value of freshness lost on the way, weighed against each other. No prices are built in: the screens show km, minutes late and freshness lost (as a share of the goods' value). If the office enters its own prices on the Plan screen (per km, per late minute, per crate of goods), the day is shown in ₹ and the routes are chosen with those prices. Until then the planner uses its own weights (`COST_PER_KM`, `COST_PER_LATE_MINUTE`, `VALUE_PER_LOAD_UNIT`), which are only for comparing and are never shown as money. |
| Open doors | While the doors are open at a stop, the goods still on board warm towards the outside temperature and cool back after they close (`DOOR_WARM_TAU_MINUTES`, `DOOR_COOL_TAU_MINUTES`). Plans assume `DOOR_MINUTES` (5) at each stop; the driver's real door times replace that. The driver's door timer shows what the opening is costing the goods for later stops, and the day report notes doors open more than twice as long as usual, with what it cost. |
| Freshness | Arrhenius temperature–time decay: freshness halves after the product's half-life at its storage temperature, faster when warmer. Below 70% a delivery is rejected. |
| Risk | Exposure score: planned hours on the road × spoilage rate. |
| Problems on the road | Each recovery option (keep the plan, change the stop order, send the spare truck, wait for repair, try a shop again later, bring goods back) is simulated with the same model, and the best balance of distance, lateness and freshness is suggested. An option is applied only if the truck's situation has not changed since it was worked out. |
| Travel times and weather | Google Routes API (live traffic, optional), OSRM and OpenStreetMap, Open-Meteo. |
| Stack | React + TypeScript + Vite, Leaflet; Python + FastAPI; PostgreSQL; hosted on Vercel. |

### Why assignment and routing are solved together

`experiments/compare_planners.py` compares this with assigning trucks first using OR-Tools CP-SAT and then ordering each truck's stops. On the test day and 10 random Bengaluru days, solving together was cheaper in 10 of 11 cases and 14% cheaper overall, so the app uses it. Run it with `python experiments/compare_planners.py` (offline, about a minute).

## Two sites: office and driver

The office app and the driver app are separate sites built from the same code:

- **Office:** this project (`vercel.json`), for example https://coldchain-console.vercel.app
- **Driver:** a second Vercel project with Root Directory `driver-site`, for example https://coldchain-driver.vercel.app

The driver site forwards everything under `/api` to the office site, so both use one database and always show the same day.
Set `DRIVER_APP_URL` on the office project to the driver site's address so the backend accepts changes made from there.
Both sites use the same password.

## Driver phone features

- **Live position:** while the driver app is open it sends the phone's GPS position about every 30 seconds. The office's
  Live map shows it ("GPS 08:41"); without a recent position it shows the estimated position from the plan.
  Phones pause web pages in the background, so keep the app on screen while driving.
- **Signature:** the receiver signs on the phone before a delivery is confirmed. The office opens it from the Overview or the Live map.

## Product properties and AI

Which products may share a truck follows from each product's properties: strong smell, picks up smells, gives off or is
spoiled by ripening gas, raw meat or fish, eaten without cooking, medicine. When a new product is typed in, Google Gemini
suggests its properties (set `GEMINI_API_KEY`, from Google AI Studio). The office checks and can change them before saving.
Without a key, the usual properties of the product's kind are suggested.
