import { api } from "@/api";
import type { Route, StopItem } from "@/api/types";
import { useMyTruck } from "@/lib/myTruck";
import { isWarm, quantityLabel } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

/** The route of a truck, or a clear message when this phone has no truck yet. */
export function routeOf(truck: string) {
  if (!truck) return Promise.reject(new Error("Choose your truck on the Truck tab first."));
  return api.getDriverRoute(truck);
}

/** Loads the route of the truck this phone belongs to. */
export function useMyRoute() {
  const truck = useMyTruck();
  return useAsync(() => routeOf(truck), [truck]);
}
export const cargoChip = (r: Route) => ({ temp: r.cargoTemp, warm: isWarm(r) });
/** Goods can be delivered only once they are on board: loaded at the depot, or taken over on the road by a spare truck. */
export const mustLoadFirst = (r: Route) => r.needsLoading && !r.loadedAt;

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
