import { useState } from "react";
import { api } from "@/api";
import { CATEGORIES, UNITS, type Category, type NewOrder, type OrderItem, type Product, type Unit } from "@/api/types";
import { AsyncView, Badge, Button, Card, Field, LinkButton, Notice, PageHeader, Select, TextInput } from "@/components/ui";
import { conflictsWithin, findProduct, keepApartFrom, TRUCK_LABEL, truckTypeFor } from "@/lib/compatibility";
import { shelfLifeText } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

const DEPOT = "Peenya depot";

/** One product line in the form. Numbers are kept as typed text until the order is added. */
type ItemDraft = {
  product: string; category: Category | ""; quantity: string; unit: Unit;
  life: string; lifeUnit: "days" | "hours"; minC: string; maxC: string;
  /** True once the user changed a value the product list had filled in. */
  edited: boolean;
};
const emptyItem = (): ItemDraft => ({ product: "", category: "", quantity: "", unit: "kg", life: "", lifeUnit: "days", minC: "", maxC: "", edited: false });
const emptyForm = () => ({ pickupChoice: DEPOT, pickupAddress: "", shop: "", drop: "", from: "08:00", until: "11:00", packedOn: new Date().toISOString().slice(0, 10), items: [emptyItem()] });

/** Fills a line from the product list. */
function fromList(p: Product, typed: string): ItemDraft {
  const life = p.shelfLifeHours % 24 === 0 ? { life: String(p.shelfLifeHours / 24), lifeUnit: "days" as const } : { life: String(p.shelfLifeHours), lifeUnit: "hours" as const };
  return { product: typed, category: p.category, quantity: "", unit: p.defaultUnit, ...life, minC: String(p.storageMinC), maxC: String(p.storageMaxC), edited: false };
}

const num = (v: string) => (v.trim() === "" ? NaN : Number(v));

/** Turns a form line into an order line, or explains what is missing. */
function toOrderItem(it: ItemDraft, products: Product[]): OrderItem | string {
  const name = it.product.trim();
  if (!name) return "Each product needs a name.";
  if (!(num(it.quantity) > 0)) return `Please enter how much ${name} to deliver.`;
  if (!it.category) return `Please choose what kind of product ${name} is.`;
  if (!(num(it.life) > 0)) return `Please enter how long ${name} stays fresh.`;
  const minC = num(it.minC), maxC = num(it.maxC);
  if (Number.isNaN(minC) || Number.isNaN(maxC)) return `Please enter the storage temperature for ${name}.`;
  if (minC > maxC) return `For ${name}, the lowest temperature must not be above the highest.`;
  const known = findProduct(name, products);
  return { product: known?.name ?? name, category: it.category, quantity: num(it.quantity), unit: it.unit, shelfLifeHours: num(it.life) * (it.lifeUnit === "days" ? 24 : 1),
    storageMinC: minC, storageMaxC: maxC, source: known && !it.edited ? "list" : "entered" };
}

function ProductLine({ it, index, count, products, onChange, onRemove }: { it: ItemDraft; index: number; count: number; products: Product[]; onChange: (next: ItemDraft) => void; onRemove: () => void }) {
  const known = it.product.trim() ? findProduct(it.product, products) : undefined;
  const edit = (patch: Partial<ItemDraft>) => onChange({ ...it, ...patch, edited: true });
  const minC = num(it.minC), maxC = num(it.maxC);
  const truck = !Number.isNaN(minC) && !Number.isNaN(maxC) && minC <= maxC ? truckTypeFor(minC, maxC) : undefined;
  const apart = it.category && truck ? keepApartFrom({ product: it.product, category: it.category, storageMinC: minC, storageMaxC: maxC, ethyleneProducer: known?.ethyleneProducer, ethyleneSensitive: known?.ethyleneSensitive }, products) : [];
  // One line per reason: "Kept apart from A, B, C and 4 more: reason."
  const byReason = [...new Set(apart.map((a) => a.reason))].map((reason) => {
    const names = apart.filter((a) => a.reason === reason).map((a) => a.product);
    return { reason, text: names.length > 3 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ") };
  });

  return (
    <div className="stack-sm" style={{ border: "1px solid var(--ice-300)", borderRadius: "var(--radius)", padding: 12 }}>
      <div className="row-between"><span className="strong">Product {index + 1}</span>{count > 1 && <Button variant="secondary" onClick={onRemove}>Remove</Button>}</div>

      <Field label="Product name" hint="Type the actual product, e.g. Pomfret, Toned milk, Covishield. Suggestions appear as you type.">{(id) => (
        <TextInput id={id} list="product-names" placeholder="e.g. Alphonso mango" value={it.product}
          onChange={(e) => { const typed = e.target.value; const p = findProduct(typed, products); onChange(p ? fromList(p, typed) : { ...it, product: typed, edited: true }); }} />
      )}</Field>
      {it.product.trim() && (known
        ? <Notice><b>Found in your product list.</b> The details below are filled in. Change any of them if yours is different.</Notice>
        : <Notice><b>New product.</b> Fill in the details below once; it is saved to your product list for next time.</Notice>)}

      <div className="grid-2">
        <Field label="Quantity">{(id) => <TextInput id={id} type="number" min={0} step="any" placeholder="e.g. 20" value={it.quantity} onChange={(e) => onChange({ ...it, quantity: e.target.value })} />}</Field>
        <Field label="Unit">{(id) => <Select id={id} value={it.unit} onChange={(e) => onChange({ ...it, unit: e.target.value as Unit })}>{UNITS.map((u) => <option key={u}>{u}</option>)}</Select>}</Field>
      </div>

      <Field label="Kind of product" hint="Decides what it may travel with.">{(id) => (
        <Select id={id} value={it.category} onChange={(e) => edit({ category: e.target.value as Category })}><option value="">Choose…</option>{CATEGORIES.map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}</Select>
      )}</Field>

      <div className="grid-2">
        <Field label="Stays fresh for" hint={it.category === "vaccines and medicines" ? "For vaccines, the time left until the expiry date." : undefined}>{(id) => <TextInput id={id} type="number" min={0} step="any" placeholder="e.g. 5" value={it.life} onChange={(e) => edit({ life: e.target.value })} />}</Field>
        <Field label="In">{(id) => <Select id={id} value={it.lifeUnit} onChange={(e) => edit({ lifeUnit: e.target.value as "days" | "hours" })}><option>days</option><option>hours</option></Select>}</Field>
      </div>
      <div className="grid-2">
        <Field label="Keep at least (°C)">{(id) => <TextInput id={id} type="number" step="any" placeholder="e.g. 2" value={it.minC} onChange={(e) => edit({ minC: e.target.value })} />}</Field>
        <Field label="Keep at most (°C)">{(id) => <TextInput id={id} type="number" step="any" placeholder="e.g. 8" value={it.maxC} onChange={(e) => edit({ maxC: e.target.value })} />}</Field>
      </div>

      {truck && (
        <div className="small stack-sm">
          <div><Badge tone="primary">{TRUCK_LABEL[truck]}</Badge></div>
          {byReason.map((r) => <div key={r.reason} className="muted">Kept apart from {r.text}: {r.reason}.</div>)}
        </div>
      )}
    </div>
  );
}

export function OrdersPage() {
  const state = useAsync(async () => ({ orders: await api.getOrders(), products: await api.getProducts() }));
  const [form, setForm] = useState(emptyForm);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const set = <K extends keyof ReturnType<typeof emptyForm>>(key: K, value: ReturnType<typeof emptyForm>[K]) => { setForm((f) => ({ ...f, [key]: value })); setError(""); setSaved(""); };

  async function addOrder(products: Product[]) {
    const pickup = form.pickupChoice === "other" ? form.pickupAddress.trim() : form.pickupChoice;
    if (!pickup || !form.shop.trim() || !form.drop.trim()) return setError("Please fill the pick-up location, the shop and the drop location.");
    const items: OrderItem[] = [];
    for (const it of form.items) { const r = toOrderItem(it, products); if (typeof r === "string") return setError(r); items.push(r); }
    // New products are saved, so next time their details fill in by themselves.
    const newOnes = items.filter((it) => !findProduct(it.product, products));
    await Promise.all(newOnes.map((it) => api.addProduct({ name: it.product, category: it.category, storageMinC: it.storageMinC, storageMaxC: it.storageMaxC, shelfLifeHours: it.shelfLifeHours, defaultUnit: it.unit })));
    const order: NewOrder = { shop: form.shop.trim(), pickup, drop: form.drop.trim(), items, deliverFrom: form.from, deliverUntil: form.until, packedOn: form.packedOn };
    await api.addOrder(order);
    setForm(emptyForm());
    setSaved(`Order for ${order.shop} added.${newOnes.length ? ` ${newOnes.map((n) => n.product).join(", ")} saved to your product list.` : ""}`);
    await state.reload();
  }

  return (
    <AsyncView state={state}>{({ orders, products }) => {
      const typed = form.items.map((it) => ({ product: it.product || "this product", category: (it.category || "other") as Category, storageMinC: num(it.minC), storageMaxC: num(it.maxC), ...(findProduct(it.product, products) ?? {}) }))
        .filter((x) => !Number.isNaN(x.storageMinC) && !Number.isNaN(x.storageMaxC));
      const clashes = conflictsWithin(typed);
      return (
        <>
          <PageHeader title="Step 1 · Add today's orders" subtitle="One entry per delivery. A delivery can carry several products."
            actions={<><Button variant="secondary">Upload a list (Excel or CSV)</Button><LinkButton to="/trucks">Next: check trucks</LinkButton></>} />
          {saved && <Notice>{saved}</Notice>}
          <div className="split">
            <div className="side" style={{ flexBasis: 420 }}>
              <Card label="New order">
                <div className="stack">
                  <h2>New order</h2>
                  <div className="section-label">Where</div>
                  <Field label="Pick-up location">{(id) => (
                    <Select id={id} value={form.pickupChoice} onChange={(e) => set("pickupChoice", e.target.value)}><option value={DEPOT}>{DEPOT} (your depot)</option><option value="other">Another address</option></Select>
                  )}</Field>
                  {form.pickupChoice === "other" && <Field label="Pick-up address">{(id) => <TextInput id={id} placeholder="e.g. KR Market, Bengaluru" value={form.pickupAddress} onChange={(e) => set("pickupAddress", e.target.value)} />}</Field>}
                  <Field label="Deliver to (shop, hospital or customer)">{(id) => <TextInput id={id} placeholder="e.g. Fresh Mart" value={form.shop} onChange={(e) => set("shop", e.target.value)} />}</Field>
                  <Field label="Drop location" hint="Type an address or area.">{(id) => <TextInput id={id} placeholder="e.g. Koramangala" value={form.drop} onChange={(e) => set("drop", e.target.value)} />}</Field>

                  <div className="section-label">What</div>
                  <datalist id="product-names">{products.map((p) => <option key={p.name} value={p.name} />)}</datalist>
                  {form.items.map((it, i) => (
                    <ProductLine key={i} it={it} index={i} count={form.items.length} products={products}
                      onChange={(next) => set("items", form.items.map((x, n) => (n === i ? next : x)))}
                      onRemove={() => set("items", form.items.filter((_, n) => n !== i))} />
                  ))}
                  {clashes.length > 0 && <Notice error>These should not travel together: {clashes.join(" ")} Pack them in separate sealed boxes or split the delivery.</Notice>}
                  <Button variant="secondary" onClick={() => set("items", [...form.items, emptyItem()])}>Add another product to this delivery</Button>
                  <Field label="Packed, harvested or made on" hint="Older stock is delivered first.">{(id) => <TextInput id={id} type="date" value={form.packedOn} onChange={(e) => set("packedOn", e.target.value)} />}</Field>

                  <div className="section-label">When</div>
                  <div className="grid-2">
                    <Field label="Deliver from">{(id) => <TextInput id={id} type="time" value={form.from} onChange={(e) => set("from", e.target.value)} />}</Field>
                    <Field label="Deliver until">{(id) => <TextInput id={id} type="time" value={form.until} onChange={(e) => set("until", e.target.value)} />}</Field>
                  </div>
                  {error && <Notice error>{error}</Notice>}
                  <Button onClick={() => void addOrder(products)}>Add order</Button>
                </div>
              </Card>
            </div>
            <div className="main">
              <Card label="Orders for today">
                <div className="row-between"><h2>Orders for today</h2><span className="muted">{orders.length} orders</span></div>
                <div className="divided" style={{ marginTop: 8 }}>
                  {orders.map((o) => (
                    <div key={o.id} className="row">
                      <div style={{ flex: "1 1 200px" }}><div className="strong">{o.shop}</div><div className="muted small">{o.pickup} to {o.drop}</div></div>
                      <div style={{ flex: "1 1 260px" }}>{o.items.map((it) => (
                        <div key={it.product}>{it.product} · {it.quantity} {it.unit} <span className="muted small">· {it.storageMinC} to {it.storageMaxC} °C · fresh for {shelfLifeText(it.shelfLifeHours)}</span></div>
                      ))}</div>
                      <div style={{ flex: "0 1 120px" }}>{o.deliverFrom} to {o.deliverUntil}</div>
                      <Button variant="secondary" onClick={() => void api.removeOrder(o.id).then(state.reload)}>Remove</Button>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          </div>
        </>
      );
    }}</AsyncView>
  );
}
