import type { Api } from "./client";

/** Deployed, the backend is on the same site under /api. While developing it runs separately on port 8000. */
const BASE = import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? "http://localhost:8000" : "/api");

/** Calls the backend and turns its error message into one the screens can show. */
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch {
    throw new Error(`Cannot reach the server at ${BASE}. Is the backend running?`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : `The server answered ${res.status}`;
    throw new Error(detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });
const id = encodeURIComponent;

/** One line per backend endpoint (see backend/app/main.py, or /docs on the running server). */
export const api: Api = {
  getMeta: () => call("/meta"),
  getProducts: () => call("/products"),
  addProduct: (product) => call("/products", post(product)),
  check: (items) => call("/check", post(items)),
  getOrders: () => call("/orders"),
  addOrder: (order) => call("/orders", post(order)),
  removeOrder: (orderId) => call(`/orders/${id(orderId)}`, { method: "DELETE" }),
  getTrucks: () => call("/trucks"),
  addTruck: (truck) => call("/trucks", post(truck)),
  removeTruck: (truckId) => call(`/trucks/${id(truckId)}`, { method: "DELETE" }),
  setTruckAvailable: (truckId, available) => call(`/trucks/${id(truckId)}/available`, post({ available })),
  getPlan: () => call("/plan"),
  rebuildPlan: () => call("/plan/rebuild", { method: "POST" }),
  getProblems: () => call("/problems"),
  chooseOption: (problemId, optionId) => call(`/problems/${id(problemId)}/choose`, post({ optionId })),
  getSummary: () => call("/summary"),
  getDriverRoute: (truckId) => call(`/driver/${id(truckId)}/route`),
  getDoorEvents: (truckId) => call(`/driver/${id(truckId)}/doors`),
  recordLoading: (truckId, doorSeconds, stopsLoaded) => call(`/driver/${id(truckId)}/loading`, post({ doorSeconds, stopsLoaded })),
  recordDelivery: (record) => call(`/driver/${id(record.truckId)}/deliveries`, post(record)),
  reportProblem: (truckId, kind, note) => call(`/driver/${id(truckId)}/problems`, post({ kind, note })),
};
export type * from "./types";
