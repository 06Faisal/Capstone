# Cold-Chain Console

A web app for delivering chilled and frozen goods (milk, fish, fruit, vaccines and more) from a depot to shops, pharmacies and hospitals.

It plans which truck goes where and in what order, keeps products that must not travel together apart, estimates how fresh each delivery will be on arrival, and tells you what to do when a truck breaks down or its cooling fails.

There are two parts:

- **Office app**, for the person planning the day.
- **Driver app**, for each driver's phone.

## Using the office app

1. **Trucks.** Add your trucks: a name or number, the type (chilled, cool or frozen), how many crates it holds and the driver. Switch off any truck that is not working today.
2. **Orders.** Add each delivery: the shop, its address, what to deliver and how much, and the hours the shop accepts deliveries. Start typing a product name and its storage temperature and shelf life fill in. New products are remembered. You can also upload a list as a CSV file (see below).
3. **Today's plan.** The app plans the routes by itself. Check them; any order it could not fit is listed with the reason.
4. **On the road.** See every truck on the map and which deliveries are done.
5. **Problems.** When a driver reports a breakdown, a cooling failure or heavy traffic, the app compares the choices (wait, send the spare truck, change the order) and suggests the cheapest.
6. **End of day.** A summary of what was delivered, on time and fresh, and what it cost.

When adding a truck you can mark it as a **spare**: it stays at the depot and is used only when another truck has a problem.

## Using the driver app

Open the site on the phone and add `/driver` to the address. On the **Truck** tab, choose your truck once; the phone remembers it.

- **Stops**: where to go next, exactly what to unload there, and how much.
- **I have arrived**: a timer runs while the doors are open, to keep the cargo cold. Confirm what was handed over and who received it.
- **Map**: the route, with a button to open turn-by-turn directions in Google Maps.
- **Help**: report a breakdown, a cooling problem, traffic or a delivery that could not be made. The office sees it straight away.

## Uploading orders from a spreadsheet

Save the sheet as CSV with these columns in the first row:

```
shop, drop, product, quantity, unit, deliver_from, deliver_until, packed_on
```

Put one product on each row. Rows with the same shop, address and times become one delivery. Times look like `08:00`. `unit` and `packed_on` may be left empty. Products must already be in the product list (add a new one once with the form).

## Running it on your own computer

You need Python 3.10 or newer and Node.js 18 or newer.

```
cd backend
pip install -r requirements.txt
uvicorn app.main:app

cd frontend          (in a second window)
npm install
npm run dev
```

Then open http://localhost:5173.

## Good to know

- Addresses are found with OpenStreetMap. If an address cannot be found, the order is listed as not planned; add the area name (for example "Koramangala") to the address.
- Maps and directions use free public services and need an internet connection.
- Storage temperatures and shelf lives in the built-in product list are typical values. Change them to match your own products.
