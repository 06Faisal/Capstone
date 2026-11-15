import { api } from "@/api";
import type { Route, StopItem } from "@/api/types";
import { useMyTruck } from "@/lib/myTruck";
import { isWarm, quantityLabel } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

/** The route of a truck, or a clear message when this phone has no truck yet. */
export function routeOf(truck: string) {
  if (!truck) return Promise.reject(new Error("choose your truck on the Truck tab first."));
  return api.getDriverRoute(truck);
}

/** Loads the route of the truck this phone belongs to. */
export function useMyRoute() {
  const truck = useMyTruck();
  return useAsync(() => routeOf(truck), [truck]);
}
export const cargoChip = (r: Route) => ({ temp: r.cargoTemp, warm: isWarm(r) });

/** "Unload here" list: one line per cargo item with where it sits and how much. */
export function ItemList({ items, title = "Unload here" }: { items: StopItem[]; title?: string }) {
  return (
    <div>
      <div className="row-between" style={{ paddingBottom: 6 }}><b>{title} · {items.length} {items.length === 1 ? "item" : "items"}</b>{items.every((it) => it.unit === items[0].unit) && items.length > 1 && <b>{quantityLabel(items)}</b>}</div>
      {items.map((it) => (
        <div key={it.name} className="item-row"><span><b>{it.name}</b> <span className="muted small">· {it.whereInTruck}</span></span><b style={{ whiteSpace: "nowrap" }}>{it.quantity} {it.unit}</b></div>
      ))}
    </div>
  );
}
