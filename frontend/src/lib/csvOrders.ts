import { dayMinutes } from "./format";
import type { NewOrder, Product, Unit } from "@/api/types";

/**
 * Reads orders from a CSV file with a header row:
 *   shop, drop, product, quantity, unit, deliver_from, deliver_until, packed_on
 * One row per product; rows with the same shop, drop and times become one delivery.
 * Products must already be in the product list (their storage details come from there).
 * unit and packed_on may be left empty (product's usual unit; today). An optional deliver_on column (2026-11-24) is the
 * day to deliver on; empty means today.
 */
export function ordersFromCsv(text: string, products: Product[], pickup: string, today: string, dayStartsAt = "04:00"): { orders: NewOrder[]; problems: string[] } {
  const rows = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).map(splitLine);
  if (rows.length < 2) return { orders: [], problems: ["The file has no order rows."] };
  const head = rows[0].map((h) => h.toLowerCase().replace(/\s+/g, "_"));
  const col = (name: string) => head.indexOf(name);
  const missing = ["shop", "drop", "product", "quantity", "deliver_from", "deliver_until"].filter((c) => col(c) < 0);
  if (missing.length) return { orders: [], problems: [`The first row must name the columns. Missing: ${missing.join(", ")}.`] };

  const byDelivery = new Map<string, NewOrder>();
  const problems: string[] = [];
  rows.slice(1).forEach((r, i) => {
    const get = (name: string) => (col(name) >= 0 ? (r[col(name)] ?? "").trim() : "");
    const line = i + 2;
    const p = products.find((x) => x.name.toLowerCase() === get("product").toLowerCase());
    const quantity = Number(get("quantity"));
    const [from, until] = [get("deliver_from"), get("deliver_until")];
    if (!p) return problems.push(`Row ${line}: “${get("product")}” is not in your product list. Add it once with the form, then upload again.`);
    if (!(quantity > 0)) return problems.push(`Row ${line}: the quantity must be a number above 0.`);
    if (!/^\d{2}:\d{2}$/.test(from) || !/^\d{2}:\d{2}$/.test(until) || dayMinutes(from, dayStartsAt) >= dayMinutes(until, dayStartsAt)) return problems.push(`Row ${line}: delivery times must look like 08:00 and 11:00, start before end.`);
    const from_ = get("pickup") || pickup;  // an optional column: where to collect the goods, when not at the depot
    const deliverOn = get("deliver_on");
    if (deliverOn && !/^\d{4}-\d{2}-\d{2}$/.test(deliverOn)) return problems.push(`Row ${line}: deliver_on must look like 2026-11-24, or be left empty for today.`);
    const key = [get("shop"), from_, get("drop"), from, until, deliverOn].join("|");
    const [collectFrom, collectUntil] = [get("collect_from"), get("collect_until")];  // optional: the supplier's hours
    if ([collectFrom, collectUntil].some((t) => t && !/^\d{2}:\d{2}$/.test(t))) return problems.push(`Row ${line}: collection times must look like 08:00.`);
    const order = byDelivery.get(key) ?? { shop: get("shop"), pickup: from_, drop: get("drop"), collectFrom: collectFrom || null, collectUntil: collectUntil || null, items: [], deliverFrom: from, deliverUntil: until, packedOn: get("packed_on") || today, deliverOn: deliverOn || null };
    order.items.push({ product: p.name, category: p.category, quantity, unit: (get("unit") || p.defaultUnit) as Unit, halfLifeHours: p.halfLifeHours,
      storageMinC: p.storageMinC, storageMaxC: p.storageMaxC, source: "list" });
    byDelivery.set(key, order);
  });
  return { orders: [...byDelivery.values()].filter((o) => o.shop && o.drop), problems };
}

/** Splits one CSV line, allowing "quoted, values". */
function splitLine(line: string): string[] {
  const out: string[] = [];
  let cur = "", quoted = false;
  for (const ch of line) {
    if (ch === '"') quoted = !quoted;
    else if (ch === "," && !quoted) { out.push(cur); cur = ""; }
    else cur += ch;
  }
  out.push(cur);
  return out;
}
