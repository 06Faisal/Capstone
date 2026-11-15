import type { Api } from "./client";

const BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) throw new Error(`The server answered ${res.status} for ${path}`);
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });

/** The real backend. Each line is one FastAPI endpoint to build. */
export const httpApi: Api = {
  getProducts: () => call("/products"),
  addProduct: (product) => call("/products", post(product)),
  getOrders: () => call("/orders"),
  addOrder: (order) => call("/orders", post(order)),
  removeOrder: (id) => call(`/orders/${id}`, { method: "DELETE" }),
  getTrucks: () => call("/trucks"),
  addTruck: (truck) => call("/trucks", post(truck)),
  setTruckAvailable: (id, available) => call(`/trucks/${id}/available`, post({ available })),
  getPlan: () => call("/plan"),
  getProblems: () => call("/problems"),
  chooseOption: (problemId, optionId) => call(`/problems/${problemId}/choose`, post({ optionId })),
  getSummary: () => call("/summary"),
  getDriverRoute: (truckId) => call(`/driver/${truckId}/route`),
  getDoorEvents: (truckId) => call(`/driver/${truckId}/doors`),
  recordLoading: (truckId, doorSeconds, stopsLoaded) => call(`/driver/${truckId}/loading`, post({ doorSeconds, stopsLoaded })),
  recordDelivery: (record) => call(`/driver/${record.truckId}/deliveries`, post(record)),
  reportProblem: (truckId, kind, note) => call(`/driver/${truckId}/problems`, post({ kind, note })),
};
