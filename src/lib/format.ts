import type { Route, Stop, StopItem } from "@/api/types";

export const rupees = (n: number) => "₹" + n.toLocaleString("en-IN");
export const clock = (seconds: number) => `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
export const spokenTime = (seconds: number) => `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
export const temperature = (t: number) => `${t.toFixed(1).replace("-", "−")} °C`;

export const totalQuantity = (items: StopItem[]) => items.reduce((a, it) => a + it.quantity, 0);
export const itemsLine = (items: StopItem[]) => (items.length === 1 ? `${items[0].name} · ${items[0].quantity} ${items[0].unit}` : `${items.length} items · ${totalQuantity(items)} in total`);

export const doneStops = (r: Route) => r.stops.filter((s) => s.status === "done");
export const openStops = (r: Route) => r.stops.filter((s) => s.status !== "done");
export const nextStop = (r: Route): Stop | undefined => r.stops.find((s) => s.status === "next") ?? r.stops.find((s) => s.status === "waiting");
export const onBoard = (r: Route) => openStops(r).reduce((a, s) => a + totalQuantity(s.items), 0);
/** A cargo is "a little warm" when it is more than 1 °C above its set temperature. */
export const isWarm = (r: Route) => r.cargoTemp > r.setTemp + 1;
