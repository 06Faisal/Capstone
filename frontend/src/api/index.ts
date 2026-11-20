import type { Api } from "./client";

/** The backend is always under /api on the same site. While developing, Vite forwards /api to port 8000 (vite.config.ts). */
const BASE = "/api";

/** Screens listen for this to show the sign-in screen when the session has ended. */
export const SIGNED_OUT = "coldchain:signed-out";

/** Calls the backend and turns its error message into one the screens can show. */
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, { headers: init?.body ? { "Content-Type": "application/json" } : undefined, credentials: "same-origin", ...init });
  } catch {
    throw new Error("The server cannot be reached. Check your internet connection and try again.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
    throw new Error(typeof body?.detail === "string" ? body.detail : res.status >= 500 ? "The server had a problem. Please try again." : "The request was not accepted.");
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });
const id = encodeURIComponent;

/** One line per backend endpoint (see backend/app/main.py). */
export const api: Api = {
  getSession: () => call("/auth/session"),
  signIn: (password) => call("/auth/login", post({ password })),
  signOut: () => call("/auth/logout", { method: "POST" }),
  getMeta: () => call("/meta"),
  getProducts: () => call("/products"),
  addProduct: (product) => call("/products", post(product)),
  suggestTraits: (name, category) => call("/products/traits", post({ name, category })),
  check: (items) => call("/check", post(items)),
  getOrders: () => call("/orders"),
  addOrder: (order) => call("/orders", post(order)),
  addOrders: (orders) => call("/orders/bulk", post(orders)),
  updateOrder: (orderId, order) => call(`/orders/${id(orderId)}`, { method: "PUT", body: JSON.stringify(order) }),
  removeOrder: (orderId) => call(`/orders/${id(orderId)}`, { method: "DELETE" }),
  getTrucks: () => call("/trucks"),
  addTruck: (truck) => call("/trucks", post(truck)),
  removeTruck: (truckId) => call(`/trucks/${id(truckId)}`, { method: "DELETE" }),
  setTruckAvailable: (truckId, available) => call(`/trucks/${id(truckId)}/available`, post({ available })),
  getPlan: () => call("/plan"),
  rebuildPlan: () => call("/plan/rebuild", { method: "POST" }),
  moveStop: (move) => call("/plan/move", { method: "POST", body: JSON.stringify(move) }),
  getProblems: () => call("/problems"),
  chooseOption: (problemId, optionId) => call(`/problems/${id(problemId)}/choose`, post({ optionId })),
  getSummary: () => call("/summary"),
  getSignature: (truckId, orderId) => call(`/signatures/${id(truckId)}/${id(orderId)}`),
  getHistory: () => call("/history"),
  getToday: () => call("/history/today"),
  getHistorySignature: (historyId, truckId, orderId) => call(`/history/${id(historyId)}/signatures/${id(truckId)}/${id(orderId)}`),
  getDriverRoute: (truckId) => call(`/driver/${id(truckId)}/route`),
  getDoorEvents: (truckId) => call(`/driver/${id(truckId)}/doors`),
  recordLoading: (truckId, doorSeconds, stopsLoaded) => call(`/driver/${id(truckId)}/loading`, post({ doorSeconds, stopsLoaded })),
  recordDelivery: (record) => call(`/driver/${id(record.truckId)}/deliveries`, post(record)),
  reportProblem: (truckId, kind, note) => call(`/driver/${id(truckId)}/problems`, post({ kind, note })),
  sendPosition: (truckId, lat, lng, accuracyM) => call(`/driver/${id(truckId)}/position`, post({ lat, lng, accuracyM })),
  recordTemperature: (truckId, tempC) => call(`/driver/${id(truckId)}/temperature`, post({ tempC })),
};
export type * from "./types";
