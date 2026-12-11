import type { Api } from "./client";

/** The backend is always under /api on the same site. While developing, Vite forwards /api to port 8000 (vite.config.ts). */
const BASE = "/api";

/** Screens listen for this to show the sign-in screen when the session has ended. */
export const SIGNED_OUT = "coldchain:signed-out";

/** The server could not be reached at all (no signal, or it is down), as opposed to an answer saying no. */
export class OfflineError extends Error {}

/** A refusal from the server. `code` names special cases, e.g. "not-there": the phone is not at the place. */
export class RefusedError extends Error {
  constructor(message: string, readonly code?: string) { super(message); }
}

/** Calls the backend and turns its error message into one the screens can show. */
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, { headers: init?.body ? { "Content-Type": "application/json" } : undefined, credentials: "same-origin", ...init });
  } catch {
    throw new OfflineError("The server cannot be reached. Check your internet connection and try again.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
    throw new RefusedError(typeof body?.detail === "string" ? body.detail : res.status >= 500 ? "The server had a problem. Please try again." : "The request was not accepted.",
      typeof body?.code === "string" ? body.code : undefined);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });
const id = encodeURIComponent;

/** One line per backend endpoint (see backend/app/main.py). */
export const api: Api = {
  getSession: () => call("/auth/session"),
  signIn: (username, password) => call("/auth/login", post({ username, password })),
  signInDriver: (truckId, code) => call("/auth/driver-login", post({ truckId, code })),
  askSignIn: (truckId) => call("/auth/driver-request", post({ truckId })),
  waitSignIn: (requestId, secret) => call(`/auth/driver-request/${id(requestId)}/wait`, post({ secret })),
  getSignInRequests: () => call("/sign-in-requests"),
  decideSignIn: (requestId, allow) => call(`/sign-in-requests/${id(requestId)}/decide`, post({ allow })),
  signOut: () => call("/auth/logout", { method: "POST" }),
  signOutEverywhere: () => call("/auth/logout-everywhere", { method: "POST" }),
  changePassword: (current, next) => call("/auth/password", post({ current, new: next })),
  getUsers: () => call("/users"),
  addUser: (user) => call("/users", post(user)),
  changeUser: (username, change) => call(`/users/${id(username)}`, { method: "PUT", body: JSON.stringify(change) }),
  resetPassword: (username, password) => call(`/users/${id(username)}/password`, post({ password })),
  removeUser: (username) => call(`/users/${id(username)}`, { method: "DELETE" }),
  getAudit: () => call("/audit"),
  getSignInAlert: () => call("/audit/sign-ins"),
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
  newDriverCode: (truckId) => call(`/trucks/${id(truckId)}/driver-code`, { method: "POST" }),
  removeDriverCode: (truckId) => call(`/trucks/${id(truckId)}/driver-code`, { method: "DELETE" }),
  addTruck: (truck) => call("/trucks", post(truck)),
  updateTruck: (truckId, truck) => call(`/trucks/${id(truckId)}`, { method: "PUT", body: JSON.stringify(truck) }),
  removeTruck: (truckId) => call(`/trucks/${id(truckId)}`, { method: "DELETE" }),
  setTruckAvailable: (truckId, available) => call(`/trucks/${id(truckId)}/available`, post({ available })),
  getPlan: () => call("/plan"),
  previewPlan: (day) => call(`/plan/preview?day=${id(day)}`),
  rebuildPlan: () => call("/plan/rebuild", { method: "POST" }),
  moveStop: (move) => call("/plan/move", { method: "POST", body: JSON.stringify(move) }),
  getProblems: () => call("/problems"),
  chooseOption: (problemId, optionId) => call(`/problems/${id(problemId)}/choose`, post({ optionId })),
  getSummary: () => call("/summary"),
  getPermissions: () => call("/permissions"),
  getPrices: () => call("/settings/prices"),
  setPrices: (prices) => call("/settings/prices", { method: "PUT", body: JSON.stringify(prices) }),
  decidePermission: (permissionId, allow) => call(`/permissions/${id(permissionId)}/decide`, post({ allow })),
  askPermission: (truckId, stopId, reason, position) => call(`/driver/${id(truckId)}/permissions`, post({ stopId, reason, position })),
  getSignature: (truckId, orderId) => call(`/signatures/${id(truckId)}/${id(orderId)}`),
  getHistory: (options = {}) => {
    const query = new URLSearchParams(Object.entries(options).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)]));
    return call(`/history${query.size ? `?${query}` : ""}`);
  },
  getToday: () => call("/history/today"),
  getHistorySignature: (historyId, truckId, orderId) => call(`/history/${id(historyId)}/signatures/${id(truckId)}/${id(orderId)}`),
  getDriverRoute: (truckId) => call(`/driver/${id(truckId)}/route`),
  getDoorEvents: (truckId) => call(`/driver/${id(truckId)}/doors`),
  sendPosition: (truckId, lat, lng, accuracyM) => call(`/driver/${id(truckId)}/position`, post({ lat, lng, accuracyM })),
};
export type * from "./types";
