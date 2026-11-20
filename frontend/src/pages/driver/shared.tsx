import { api, OfflineError } from "@/api";
import type { Route, StopItem } from "@/api/types";
import { useMyTruck } from "@/lib/myTruck";
import { isWarm, quantityLabel } from "@/lib/format";
import { useOutbox, type Job } from "@/lib/outbox";
import { useAsync } from "@/lib/useAsync";

const CACHE = "coldchain-route:";

/** The route of a truck, or a clear message when this phone has no truck yet. Without signal, the route last loaded. */
export async function routeOf(truck: string): Promise<Route> {
  if (!truck) throw new Error("Choose your truck on the Truck tab first.");
  try {
    const route = await api.getDriverRoute(truck);
    try { localStorage.setItem(CACHE + truck, JSON.stringify(route)); } catch { /* storage blocked */ }
    return route;
  } catch (e) {
    const saved = e instanceof OfflineError ? localStorage.getItem(CACHE + truck) : null;
    if (saved) return JSON.parse(saved) as Route;
    throw e;
  }
}

/** The route as the driver has made it so far: what is still waiting on the phone to be sent counts as done. */
export function withPending(route: Route, jobs: Job[]): Route {
  const mine = jobs.filter((j) => j.truck === route.truckId);
  const delivered = new Map(mine.filter((j) => j.kind === "delivery" && j.stopId).map((j) => [j.stopId!, String(j.body.at ?? "")]));
  const loading = mine.find((j) => j.kind === "loading");
  if (!delivered.size && !loading) return route;
  let next = false;
  const stops = route.stops.map((s) => {
    if (delivered.has(s.stopId)) return { ...s, status: "done" as const, deliveredAt: delivered.get(s.stopId) ?? s.deliveredAt, signed: true };
    if (s.status === "done" || s.status === "waiting") return s;
    const status = next ? "later" as const : "next" as const;
    next = true;
    return { ...s, status };
  });
  return { ...route, stops, loadedAt: route.loadedAt ?? (loading ? String(loading.body.at ?? "") : null) };
}

/** Loads the route of the truck this phone belongs to, with what is waiting to be sent counted in. */
export function useMyRoute() {
  const truck = useMyTruck();
  const state = useAsync(() => routeOf(truck), [truck]);
  const { jobs } = useOutbox();
  return { ...state, data: state.data && withPending(state.data, jobs) };
}
export const cargoChip = (r: Route) => ({ temp: r.cargoTemp, warm: isWarm(r) });
/** Goods can be delivered only once they are on board: loaded at the depot, or taken over on the road by a spare truck. */
export const mustLoadFirst = (r: Route) => r.needsLoading && !r.loadedAt;
/** The drops loaded at the depot (not the goods collected on the way), in the order they are delivered. */
export const loadedAtDepot = (r: Route) => {
  const collected = new Set(r.stops.filter((s) => s.kind === "collect").map((s) => s.orderId));
  return r.stops.filter((s) => s.kind === "drop" && !collected.has(s.orderId));
};

/** "Unload here" list: one line per cargo item with where it sits and how much. */
export function ItemList({ items, title = "Unload here" }: { items: StopItem[]; title?: string }) {
  const sameUnit = items.length > 1 && items.every((it) => it.unit === items[0].unit);
  return (
    <div>
      <div className="row-between" style={{ paddingBottom: 6 }}><span className="strong">{title}</span><span className="muted small">{sameUnit ? quantityLabel(items) : `${items.length} ${items.length === 1 ? "item" : "items"}`}</span></div>
      {items.map((it) => (
        <div key={it.name} className="item-row"><span><span className="strong">{it.name}</span><span className="muted small" style={{ display: "block" }}>{it.whereInTruck}</span></span><span className="strong nowrap">{it.quantity} {it.unit}</span></div>
      ))}
    </div>
  );
}
