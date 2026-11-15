import type { Api } from "../client";
import type { Order, Truck } from "../types";
import { doorEvents, orders, plan, problems, routes, summary, trucks } from "./data";
import { products } from "./products";

/** Sample data kept in memory, so the app works with no backend. Resets when the page reloads. */
const wait = <T,>(value: T): Promise<T> => new Promise((resolve) => setTimeout(() => resolve(structuredClone(value)), 120));
let nextId = 1;

export const sampleApi: Api = {
  getProducts: () => wait(products),
  addProduct: (product) => { if (!products.some((p) => p.name.toLowerCase() === product.name.toLowerCase())) products.push(product); return wait(product); },
  getOrders: () => wait(orders),
  addOrder: (order) => { const created: Order = { ...order, id: `new-${nextId++}` }; orders.unshift(created); return wait(created); },
  removeOrder: (id) => { const i = orders.findIndex((o) => o.id === id); if (i >= 0) orders.splice(i, 1); return wait(undefined); },
  getTrucks: () => wait(trucks),
  addTruck: (truck) => { const created: Truck = { ...truck, role: "Regular route truck", availableToday: true }; trucks.push(created); return wait(created); },
  setTruckAvailable: (id, available) => { const t = trucks.find((x) => x.id === id); if (t) t.availableToday = available; return wait(undefined); },
  getPlan: () => wait(plan),
  getProblems: () => wait(problems),
  chooseOption: (problemId, optionId) => { const p = problems.find((x) => x.id === problemId); if (p) p.chosenOptionId = optionId; return wait(undefined); },
  getSummary: () => wait(summary),
  getDriverRoute: (truckId) => { const r = routes.find((x) => x.truckId === truckId); return r ? wait(r) : Promise.reject(new Error(`No route for truck ${truckId}`)); },
  getDoorEvents: (truckId) => {
    const route = routes.find((x) => x.truckId === truckId);
    const fromStops = (route?.stops ?? []).filter((s) => s.status === "done").map((s) => ({ place: `${s.shop}, ${s.area}`, time: s.deliveredAt ?? "", detail: `${s.items.length === 1 ? `${s.items[0].quantity} ${s.items[0].unit}` : `${s.items.length} items`} out`, minutes: s.doorMinutes ?? 0 }));
    return wait([...(doorEvents[truckId] ?? []), ...fromStops]);
  },
  recordLoading: (truckId, doorSeconds, stopsLoaded) => {
    doorEvents[truckId] = [{ place: "Loading at Peenya depot", time: "now", detail: `${stopsLoaded} stops loaded`, minutes: Math.round(doorSeconds / 60) }];
    return wait(undefined);
  },
  recordDelivery: (record) => {
    const route = routes.find((x) => x.truckId === record.truckId);
    const stop = route?.stops.find((s) => s.number === record.stopNumber);
    if (route && stop) {
      stop.status = "done"; stop.deliveredAt = new Date().toTimeString().slice(0, 5); stop.doorMinutes = Math.max(1, Math.round(record.doorSeconds / 60));
      const next = route.stops.find((s) => s.status === "later"); if (next) next.status = "next";
    }
    return wait(undefined);
  },
  reportProblem: () => wait(undefined),
};
