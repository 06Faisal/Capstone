import type { Route, Stop, StopItem } from "@/api/types";

export const rupees = (n: number) => "₹" + n.toLocaleString("en-IN");
export const clock = (seconds: number) => `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
export const spokenTime = (seconds: number) => `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
export const temperature = (t: number) => `${t.toFixed(1).replace("-", "−")} °C`;

const totalQuantity = (items: StopItem[]) => items.reduce((a, it) => a + it.quantity, 0);
/** "22 crates" when every item uses the same unit; otherwise "3 items" (adding kg to litres means nothing). */
export const quantityLabel = (items: StopItem[]) => {
  if (items.length === 0) return "nothing";
  const unit = items[0].unit;
  return items.every((it) => it.unit === unit) ? `${totalQuantity(items)} ${unit}` : `${items.length} items`;
};
export const itemsLine = (items: StopItem[]) => {
  if (items.length === 1) return `${items[0].name}, ${items[0].quantity} ${items[0].unit}`;
  const total = quantityLabel(items);
  return total === `${items.length} items` ? total : `${items.length} items, ${total}`;
};
/** 36 gives "36 hours", 120 gives "5 days". */

export const halfLifeText = (hours: number) => (hours < 48 && hours % 24 !== 0 ? `${hours} hours` : `${Math.round(hours / 24)} days`);

/**
 * Minutes into the operating day, which runs from `dayStartsAt` (e.g. 04:00) to the same time next morning:
 * a night shift's 01:30 comes after its 23:00. Use it to compare or sort times; never compare "HH:MM" text.
 */
export function dayMinutes(hhmm: string, dayStartsAt = "04:00"): number {
  const m = Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
  const start = Number(dayStartsAt.slice(0, 2)) * 60 + Number(dayStartsAt.slice(3, 5));
  return m < start ? m + 24 * 60 : m;
}

/** A stop where goods are collected for a shop (before they are dropped there), as opposed to a drop. */
export const isCollect = (s: Stop) => s.kind === "collect";
/** How a stop is named on every screen: the shop, or "Collect for <shop>". */
export const stopTitle = (s: Stop) => (isCollect(s) ? `Collect for ${s.shop}` : s.shop);
/** The deliveries of a route (its drops), without the collections made for them. */
export const drops = (r: Route) => r.stops.filter((s) => !isCollect(s));
export const doneStops = (r: Route) => r.stops.filter((s) => s.status === "done");
export const openStops = (r: Route) => r.stops.filter((s) => s.status !== "done");
export const nextStop = (r: Route): Stop | undefined => r.stops.find((s) => s.status === "next") ?? r.stops.find((s) => s.status === "waiting");
/** How many product lines are still in the truck. */
export const onBoard = (r: Route) => openStops(r).reduce((a, s) => a + s.items.length, 0);
/** A cargo is "a little warm" when it is more than 1 °C above its set temperature. */
/** Warmer than the goods on board accept (the same limit the server uses to tell the office). */
export const isWarm = (r: Route) => r.cargoTemp > r.maxTemp;
/** Exposure score as the share of freshness expected to be lost on the road: "1.4%". */
export const riskText = (risk: number) => `${(risk * 100).toFixed(1)}%`;

/** "1 truck", "3 trucks", "1 delivery", "2 deliveries". */
export const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Today's date on this device as YYYY-MM-DD (not the UTC date, which is still yesterday before 05:30 in India). */
export const localDate = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** A day as the screens show it, e.g. "Tue 24 Nov", from "2026-11-24". */
export const dayText = (iso: string) => {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
};
/** "2026-11-24" plus `days`. */
export const addDays = (iso: string, days: number) => {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + days);
  return localDate(d);
};

/** A distance as a driver says it: "350 m", "3.2 km". */
export const awayText = (m: number) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m / 10) * 10} m`);
