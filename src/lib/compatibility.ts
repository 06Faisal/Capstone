import type { Category, OrderItem, Product, TruckType } from "@/api/types";

/** Which truck a storage range needs. Frozen: kept at −15 °C or colder. Cool: must stay at 10 °C or warmer. Otherwise chilled. */
export function truckTypeFor(storageMinC: number, storageMaxC: number): TruckType {
  if (storageMaxC <= -15) return "frozen";
  if (storageMinC >= 10) return "cool";
  return "chilled";
}
export const TRUCK_LABEL: Record<TruckType, string> = { chilled: "Chilled truck (about 3 °C)", cool: "Cool truck (about 13 °C)", frozen: "Frozen truck (−18 °C)" };

type Line = Pick<OrderItem, "product" | "category" | "storageMinC" | "storageMaxC"> & Partial<Pick<Product, "ethyleneProducer" | "ethyleneSensitive">>;

/**
 * Pairs of kinds that must not share a truck, with the reason shown to the user.
 * Edit this list to change the rules. A pair only applies when there is a real reason.
 */
const KEEP_APART: { a: Category; b: Category; reason: string }[] = [
  { a: "fish and seafood", b: "dairy", reason: "fish smell passes into dairy" },
  { a: "fish and seafood", b: "eggs", reason: "fish smell passes into eggs" },
  { a: "meat and poultry", b: "dairy", reason: "raw meat must not travel with ready-to-eat food" },
  { a: "vaccines and medicines", b: "dairy", reason: "medicines travel separately from food" },
  { a: "vaccines and medicines", b: "fish and seafood", reason: "medicines travel separately from food" },
  { a: "vaccines and medicines", b: "meat and poultry", reason: "medicines travel separately from food" },
  { a: "vaccines and medicines", b: "eggs", reason: "medicines travel separately from food" },
  { a: "vaccines and medicines", b: "fruit (chill-safe)", reason: "medicines travel separately from food" },
  { a: "vaccines and medicines", b: "vegetables and greens", reason: "medicines travel separately from food" },
];

/** Every reason why two products should not share a truck. Empty when they can. */
export function conflictsBetween(x: Line, y: Line): string[] {
  const reasons: string[] = [];
  if (Math.max(x.storageMinC, y.storageMinC) > Math.min(x.storageMaxC, y.storageMaxC)) reasons.push(`they need different temperatures (${x.storageMinC} to ${x.storageMaxC} °C and ${y.storageMinC} to ${y.storageMaxC} °C)`);
  for (const r of KEEP_APART) if ((x.category === r.a && y.category === r.b) || (x.category === r.b && y.category === r.a)) reasons.push(r.reason);
  if ((x.ethyleneProducer && y.ethyleneSensitive) || (y.ethyleneProducer && x.ethyleneSensitive)) reasons.push("gas from ripening fruit spoils leafy produce");
  return reasons;
}

/** Plain-language warnings for products in one delivery that should not travel together. */
export function conflictsWithin(items: Line[]): string[] {
  const out: string[] = [];
  for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
    const r = conflictsBetween(items[i], items[j]);
    if (r.length) out.push(`${items[i].product} and ${items[j].product}: ${r.join("; ")}.`);
  }
  return out;
}

/** Products in the list that must be kept apart from this one, with reasons. */
export function keepApartFrom(p: Line, all: Product[]): { product: string; reason: string }[] {
  return all.filter((q) => q.name !== p.product).flatMap((q) => {
    const r = conflictsBetween(p, { ...q, product: q.name });
    return r.length && !r[0].startsWith("they need different") ? [{ product: q.name, reason: r[0] }] : [];
  });
}

export const findProduct = (name: string, all: Product[]) => all.find((p) => p.name.toLowerCase() === name.trim().toLowerCase());
