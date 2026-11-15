import { useSyncExternalStore } from "react";

/**
 * The truck this phone belongs to. Chosen once on the Truck tab (or with ?truck=C-02 in the link)
 * and remembered on the phone. In a real deployment this would come from the driver's login.
 */
const KEY = "coldchain-driver-truck";
const listeners = new Set<() => void>();

/** "" means not chosen yet; the Truck tab asks. */
function read(): string {
  const fromLink = new URLSearchParams(window.location.search).get("truck");
  if (fromLink) return fromLink;
  try {
    return localStorage.getItem(KEY) ?? "";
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
