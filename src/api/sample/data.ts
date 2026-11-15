import type { DaySummary, DoorEvent, Freshness, LatLng, Order, Plan, Problem, Route, Stop, StopItem, Truck, TruckType, Unit } from "../types";
import { products } from "./products";
import raw from "./routes.json";

type RawRoute = { driven: number[][]; remaining: number[][]; position: number[]; km: number; stops: [string, number, number][] };
const routesRaw = raw.routes as unknown as Record<string, RawRoute>;

const item = (name: string, quantity: number, whereInTruck: string, unit: Unit = "crates"): StopItem => ({ name, quantity, unit, whereInTruck });

type StopSeed = { shop: string; address: string; items: StopItem[]; window: [string, string]; eta: string; freshness?: Freshness; done?: [string, number] };

function buildRoute(truckId: string, truckType: TruckType, driver: string, color: string, status: Route["status"], cargoTemp: number, capacity: number, seeds: StopSeed[]): Route {
  const r = routesRaw[truckId];
  let nextMarked = false;
  const stops: Stop[] = seeds.map((s, i) => {
    const [area, lat, lng] = r.stops[i];
    let stopStatus: Stop["status"] = "later";
    if (s.done) stopStatus = "done";
    else if (status === "Broken down") stopStatus = "waiting";
    else if (!nextMarked) { stopStatus = "next"; nextMarked = true; }
    return { number: i + 1, shop: s.shop, area, address: s.address, position: [lat, lng], items: s.items, windowFrom: s.window[0], windowUntil: s.window[1], eta: s.eta,
      freshness: s.freshness ?? "Good", status: stopStatus, deliveredAt: s.done?.[0], doorMinutes: s.done?.[1] };
  });
  const loadedCrates = seeds.reduce((a, s) => a + s.items.reduce((b, it) => b + it.quantity, 0), 0);
  return { truckId, truckType, driver, color, status, cargoTemp, setTemp: truckType === "frozen" ? -18 : 3, km: r.km, loadedCrates, capacity,
    driven: r.driven as LatLng[], remaining: r.remaining as LatLng[], position: r.position as LatLng, stops };
}

export const routes: Route[] = [
  buildRoute("C-01", "chilled", "Ravi", "#1A73E8", "On time", 3.2, 300, [
    { shop: "Metro Fresh", address: "12, Tumkur Road, Yeshwanthpur", items: [item("Rohu fish", 160, "by the doors", "kg")], window: ["07:00", "09:30"], eta: "07:02", done: ["07:02", 5] },
    { shop: "Sai Stores", address: "5, Bellary Road, Hebbal", items: [item("Shimla apples", 28, "rear right"), item("Pomfret", 60, "rear left", "kg")], window: ["07:30", "10:30"], eta: "08:55" },
    { shop: "Family Mart", address: "88, Doddaballapur Road, Yelahanka", items: [item("Shimla apples", 22, "middle")], window: ["08:00", "11:00"], eta: "09:25" },
    { shop: "Good Food", address: "3, Outer Ring Road, Banaswadi", items: [item("Prawns", 50, "middle", "kg")], window: ["08:30", "11:00"], eta: "10:15", freshness: "OK" },
    { shop: "Cool Corner", address: "41, ITPL Main Road, Whitefield", items: [item("Grapes", 30, "front")], window: ["09:00", "12:30"], eta: "11:10", freshness: "OK" },
  ]),
  buildRoute("C-02", "chilled", "Imran", "#0F766E", "On time", 4.1, 300, [
    { shop: "Daily Dairy", address: "7, 1st Main Road, Yeshwanthpur", items: [item("Toned milk (packet)", 400, "by the doors", "litres")], window: ["07:00", "09:00"], eta: "07:10", done: ["07:10", 6] },
    { shop: "Nandi Stores", address: "19, Bull Temple Road, Basavanagudi", items: [item("Toned milk (packet)", 300, "middle", "litres"), item("Fresh paneer", 12, "middle", "kg")], window: ["07:30", "10:00"], eta: "07:52", done: ["07:52", 5] },
    { shop: "Lakshmi Mart", address: "60, 80 Feet Road, Banashankari", items: [item("Spinach (palak)", 20, "rear right")], window: ["08:00", "10:30"], eta: "08:30", done: ["08:30", 6] },
    { shop: "Green Leaf", address: "24, 9th Main Road, Jayanagar 4th Block", items: [item("Spinach (palak)", 12, "rear left, green crates"), item("Toned milk (packet)", 80, "middle, blue crates", "litres"), item("Fresh paneer", 10, "middle, white box", "kg")], window: ["09:00", "11:30"], eta: "09:12" },
    { shop: "Green Basket", address: "14, 27th Main Road, HSR Layout", items: [item("Coriander leaves", 18, "front"), item("Curd (dahi)", 40, "front", "kg")], window: ["09:30", "13:00"], eta: "10:05", freshness: "OK" },
  ]),
  buildRoute("C-03", "chilled", "Suresh", "#C2410C", "Broken down", 3.0, 300, [
    { shop: "Milk Point", address: "2, Dr Rajkumar Road, Rajajinagar", items: [item("Toned milk (packet)", 380, "by the doors", "litres")], window: ["07:00", "09:30"], eta: "07:05", done: ["07:05", 6] },
    { shop: "Veg World", address: "33, Sampige Road, Malleshwaram", items: [item("Spinach (palak)", 26, "rear left")], window: ["07:30", "12:00"], eta: "Waiting", freshness: "Watch" },
    { shop: "Daily Needs", address: "100 Feet Road, Indiranagar", items: [item("Full cream milk (packet)", 320, "middle", "litres")], window: ["08:00", "11:00"], eta: "Waiting", freshness: "OK" },
    { shop: "Organic Hub", address: "80 Feet Road, Koramangala", items: [item("Coriander leaves", 18, "middle")], window: ["09:00", "11:30"], eta: "Waiting", freshness: "OK" },
    { shop: "Farm Shop", address: "Sector 2, HSR Layout", items: [item("Curd (dahi)", 150, "front", "kg")], window: ["09:30", "13:00"], eta: "Waiting", freshness: "OK" },
  ]),
  buildRoute("C-04", "chilled", "Joseph", "#6D28D9", "On time", 2.9, 300, [
    { shop: "Sea Catch", address: "Magadi Road, Vijayanagar", items: [item("Pomfret", 200, "by the doors", "kg")], window: ["07:00", "09:00"], eta: "07:00", done: ["07:00", 7] },
    { shop: "Fresh Mart", address: "5th Block, Koramangala", items: [item("Prawns", 180, "rear left", "kg")], window: ["08:00", "10:30"], eta: "08:05", freshness: "Watch", done: ["08:05", 6] },
    { shop: "City Super", address: "11th Main, Jayanagar", items: [item("Shimla apples", 20, "rear right")], window: ["08:30", "12:00"], eta: "08:50" },
    { shop: "Fruit Bay", address: "24th Main, JP Nagar", items: [item("Grapes", 24, "middle")], window: ["09:00", "12:00"], eta: "09:35" },
    { shop: "Ocean Fresh", address: "16th Main, BTM Layout", items: [item("Rohu fish", 160, "middle", "kg")], window: ["09:00", "11:30"], eta: "10:10", freshness: "Watch" },
    { shop: "E-City Mart", address: "Phase 1, Electronic City", items: [item("Shimla apples", 26, "front")], window: ["10:00", "13:30"], eta: "11:00", freshness: "OK" },
  ]),
  buildRoute("F-01", "frozen", "Manju", "#334155", "On time", -18.4, 250, [
    { shop: "Frost House", address: "8th Cross, Malleshwaram", items: [item("Frozen green peas", 350, "by the doors", "packets")], window: ["07:00", "10:00"], eta: "07:00", done: ["07:00", 7] },
    { shop: "Ice Box", address: "12th Main, Indiranagar", items: [item("Ice cream", 400, "rear", "litres")], window: ["07:30", "11:00"], eta: "07:55", done: ["07:55", 5] },
    { shop: "Cool Corner", address: "41, ITPL Main Road, Whitefield", items: [item("Frozen chicken", 400, "middle", "kg")], window: ["08:30", "12:30"], eta: "08:50", done: ["08:50", 6] },
    { shop: "Chill Zone", address: "Outer Ring Road, Marathahalli", items: [item("Ice cream", 350, "front", "litres")], window: ["09:00", "12:00"], eta: "09:25" },
  ]),
];

export const plan: Plan = {
  date: "Mon 9 Nov", depotName: "Peenya depot, Bengaluru", depot: raw.depot as LatLng, estimatedCost: 18260,
  totalKm: Math.round(routes.reduce((a, r) => a + r.km, 0)),
  checks: [
    "Frozen food is only on the frozen truck.",
    "Fish and milk products are on different trucks.",
    "Apples and leafy greens are on different trucks.",
    "No truck carries more than it holds.",
    "Fish, prawns and other quick-spoiling goods are delivered early in each route.",
  ],
  routes,
};

export const trucks: Truck[] = [
  ...routes.map((r) => ({ id: r.truckId, type: r.truckType, capacity: r.capacity, driver: r.driver, role: "Regular route truck", availableToday: true })),
  { id: "C-05", type: "chilled", capacity: 300, driver: "On call", role: "Spare: stays at the depot for emergencies", availableToday: false },
];

export const orders: Order[] = routes.flatMap((r) => r.stops.map((s) => ({
  id: `${r.truckId}-${s.number}`, shop: s.shop, pickup: "Peenya depot", drop: s.area,
  items: s.items.map((it) => { const p = products.find((x) => x.name === it.name)!; return { product: it.name, category: p.category, quantity: it.quantity, unit: it.unit, shelfLifeHours: p.shelfLifeHours, storageMinC: p.storageMinC, storageMaxC: p.storageMaxC, source: "list" as const }; }),
  deliverFrom: s.windowFrom, deliverUntil: s.windowUntil, packedOn: "2026-11-08",
})));

const effect = (place: string, product: string, closes: string, eta: string, late: boolean, freshness: Freshness) => ({ place, product, closes, eta, late, freshness });
export const problems: Problem[] = [{
  id: "p1", truckId: "C-03", raisedAt: "08:31", title: "Truck C-03 broke down at Rajajinagar",
  summary: "4 deliveries are waiting. Repair will take about 4 hours.",
  options: [
    { id: "wait", name: "Wait for the repair", description: "C-03 stays where it is until the mechanic finishes, then carries on with its route.", estimatedCost: 27700, onTime: "0 of 4", totalDelay: "about 10 hours", extraKm: 0, recommended: false,
      note: "No spare truck is used. All four shops receive their goods after their closing time for deliveries.",
      effects: [effect("Daily Needs, Indiranagar", "Full cream milk (packet)", "11:00", "13:10", true, "OK"), effect("Organic Hub, Koramangala", "Coriander leaves", "11:30", "13:55", true, "OK"), effect("Farm Shop, HSR Layout", "Curd (dahi)", "13:00", "14:35", true, "OK"), effect("Veg World, Malleshwaram", "Spinach (palak)", "12:00", "15:10", true, "Watch")] },
    { id: "spare", name: "Send the spare truck", description: "The spare truck leaves the depot now, takes over the cargo (about 30 minutes) and visits the shops in the planned order.", estimatedCost: 18000, onTime: "3 of 4", totalDelay: "1 hour 8 minutes", extraKm: 36, recommended: false,
      note: "Simple for the driver: same shops, same order. One delivery arrives late.",
      effects: [effect("Veg World, Malleshwaram", "Spinach (palak)", "12:00", "09:40", false, "Good"), effect("Daily Needs, Indiranagar", "Full cream milk (packet)", "11:00", "10:25", false, "Good"), effect("Organic Hub, Koramangala", "Coriander leaves", "11:30", "12:38", true, "OK"), effect("Farm Shop, HSR Layout", "Curd (dahi)", "13:00", "12:55", false, "Good")] },
    { id: "spare-best", name: "Spare truck, best new order", description: "The spare truck takes over the cargo and visits the shops in a new order chosen for the traffic right now.", estimatedCost: 17900, onTime: "3 of 4", totalDelay: "1 hour 1 minute", extraKm: 38, recommended: true,
      note: "Lowest estimated cost, but only slightly better than keeping the planned order. Either spare-truck choice is fine.",
      effects: [effect("Daily Needs, Indiranagar", "Full cream milk (packet)", "11:00", "10:05", false, "Good"), effect("Veg World, Malleshwaram", "Spinach (palak)", "12:00", "10:55", false, "Good"), effect("Organic Hub, Koramangala", "Coriander leaves", "11:30", "12:31", true, "OK"), effect("Farm Shop, HSR Layout", "Curd (dahi)", "13:00", "12:50", false, "Good")] },
  ],
}];

export const summary: DaySummary = {
  delivered: "25 of 25", onTime: "24 of 25", fresh: "25 of 25", cost: 19780, costNote: "₹1,520 more than planned",
  events: [
    { time: "08:31", title: "Truck C-03 broke down at Rajajinagar", detail: "You sent the spare truck with a new stop order. This saved about ₹9,700 compared with waiting for the repair." },
    { time: "08:40", title: "C-02 cargo slightly warm", detail: "Reached 4.1 °C after a door opening and cooled back within 20 minutes. No effect on freshness." },
    { time: "09:05", title: "Heavy traffic near Hebbal", detail: "C-01 changed the order of two stops. Both were still on time." },
  ],
  trucks: [{ id: "C-01", text: "5 deliveries · 57 km" }, { id: "C-02", text: "5 deliveries · 35 km" }, { id: "C-03", text: "1 delivery · broke down" }, { id: "C-04", text: "6 deliveries · 52 km" }, { id: "F-01", text: "4 deliveries · 40 km" }, { id: "C-05 (spare)", text: "4 deliveries · 38 km" }],
};

export const doorEvents: Record<string, DoorEvent[]> = {
  "C-02": [{ place: "Loading at Peenya depot", time: "05:25", detail: "5 stops loaded", minutes: 18 }],
};
