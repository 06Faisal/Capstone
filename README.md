# Cold-Chain Console

Plans and tracks deliveries of chilled and frozen goods (milk, fish, fruit, medicines) from a depot to shops.

It works out which truck goes where and in what order, keeps goods that must not travel together apart, predicts how fresh each delivery will be on arrival, and suggests what to do when a truck breaks down, gets stuck or its cooling fails.

There are two apps:

- **Office app**, for planning and watching the day: [coldchain-console.vercel.app](https://coldchain-console.vercel.app)
- **Driver app**, on each driver's phone: [coldchain-driver.vercel.app](https://coldchain-driver.vercel.app)

## Office: a day in five steps

1. **Trucks**: add each truck (type, size, driver).
2. **Orders**: add each delivery (shop, address, products, delivery hours), or upload a CSV.
3. **Plan**: the routes are made by themselves. Check them; anything that did not fit says why.
4. **Live map**: follow the trucks and the deliveries as they happen.
5. **Problems**: when a driver reports a problem, compare the options and pick one. Drivers asking to work away from a stop also appear here, to allow or refuse.

**Day report** and **History** show what was delivered, when, to whom (with signatures) and what went wrong.

## Driver: on the phone

1. Open the driver site, type the truck number and press **Ask the office to let me in**. The office presses **Let in**. (Or tap the sign-in link the office sends on WhatsApp.)
2. **Load the truck** at the depot, in the order shown.
3. Drive to the **next stop**. At the shop, press **I have arrived**, unload, and get the receiver's name and signature.
4. Use **Report** for a breakdown, a cooling problem, traffic or a shop that cannot take the goods.

Loading and deliveries only open when the phone's GPS shows the truck at the place. If it truly has to be done elsewhere, press **Ask the office to allow it here** and say why.

No signal? Everything is saved on the phone and sent by itself later.

## Signing in

- **Office**: the first time, sign in as `owner` with the site password, then add an account for each person under **Users**.
- **Drivers**: no password. The phone asks and the office lets it in, or the office sends a one-tap link from **Trucks → Make code**. Codes and requests work once, for 5 minutes. The phone sees only its own truck.

## Running it on your computer

You need Python 3.10+ and Node.js 20+.

```
cd backend && pip install -r requirements.txt && uvicorn app.main:app
cd frontend && npm install && npm run dev      (in a second window)
```

Open http://localhost:5173. Settings go in `backend/.env` (see `backend/.env.example`).

## More

Every screen, setting and rule in detail, and how to put it online: [docs/GUIDE.md](docs/GUIDE.md).
