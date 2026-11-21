import { useSyncExternalStore } from "react";

/**
 * The truck this phone belongs to. Chosen once on the Truck tab (or with ?truck=C-02 in the link)
 * and remembered on the phone. In a real deployment this would come from the driver's login.
 */
const KEY = "coldchain-driver-truck";
/** The same rule the server applies to truck names. */
const TRUCK_NAME = /^[A-Za-z0-9][A-Za-z0-9 ._-]{0,19}$/;
const listeners = new Set<() => void>();

/** "" means not chosen yet; the Truck tab asks. */
function read(): string {
  const fromLink = new URLSearchParams(window.location.search).get("truck");
  if (fromLink && TRUCK_NAME.test(fromLink)) {  // a link given to the driver: remembered, like choosing on the Truck tab
    try { localStorage.setItem(KEY, fromLink); } catch { /* storage blocked: it lasts until the page reloads */ }
    return fromLink;
  }
  try {
    const saved = localStorage.getItem(KEY) ?? "";
    return TRUCK_NAME.test(saved) ? saved : "";
  } catch {
    return "";
  }
}

export function setMyTruck(truckId: string) {
  try {
    localStorage.setItem(KEY, truckId);
  } catch {
    /* storage can be blocked; the choice then lasts until the page reloads */
  }
  current = truckId;
  listeners.forEach((l) => l());
}

let current = read();
export const useMyTruck = () =>
  useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => current);
