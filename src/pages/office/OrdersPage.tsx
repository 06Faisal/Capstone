import { useState } from "react";
import { api } from "@/api";
import type { NewOrder, OrderItem, Product, Unit } from "@/api/types";
import { AsyncView, Button, Card, Field, LinkButton, Notice, PageHeader, Segmented, Select, TextInput } from "@/components/ui";
import { useAsync } from "@/lib/useAsync";

const UNITS: Unit[] = ["crates", "boxes", "kg", "litres"];
const DEPOT = "Peenya depot";

type ItemDraft = { product: string; quantity: string; unit: Unit; mode: "auto" | "manual"; life: string; lifeUnit: "days" | "hours" };
const emptyItem = (): ItemDraft => ({ product: "", quantity: "", unit: "crates", mode: "auto", life: "", lifeUnit: "days" });
const emptyForm = () => ({ pickupChoice: DEPOT, pickupAddress: "", shop: "", drop: "", from: "08:00", until: "11:00", packedOn: new Date().toISOString().slice(0, 10), items: [emptyItem()] });

/** What the app knows about a typed product name: shelf life, truck type and what to keep it apart from. */
function ProductInfo({ name, products }: { name: string; products: Product[] }) {
  const p = products.find((x) => x.name.toLowerCase() === name.trim().toLowerCase());
  if (!name.trim()) return <Notice>Type a product name to see its shelf life.</Notice>;
  if (!p) return <Notice><b>Not in the product list yet.</b> The app will look up its usual shelf life when you add the order. If nothing is found you will be asked to enter it.</Notice>;
  return (
    <Notice>
      <b>Stays fresh about {p.shelfLifeDays} days when kept cold.</b>
      <div>Travels on a {p.truckType} truck.</div>
      {p.keepApart.map((k) => <div key={k.product}>Kept apart from {k.product.toLowerCase()}: {k.reason}.</div>)}
    </Notice>
  );
}

export function OrdersPage() {
  const state = useAsync(async () => ({ orders: await api.getOrders(), products: await api.getProducts() }));
  const [form, setForm] = useState(emptyForm);
  const [error, setError] = useState("");
  const set = <K extends keyof ReturnType<typeof emptyForm>>(key: K, value: ReturnType<typeof emptyForm>[K]) => { setForm((f) => ({ ...f, [key]: value })); setError(""); };
  const setItem = (i: number, patch: Partial<ItemDraft>) => set("items", form.items.map((it, n) => (n === i ? { ...it, ...patch } : it)));

  async function addOrder(products: Product[]) {
    const pickup = form.pickupChoice === "other" ? form.pickupAddress.trim() : form.pickupChoice;
    if (!pickup || !form.shop.trim() || !form.drop.trim()) return setError("Please fill the pick-up location, the shop and the drop location.");
    const items: OrderItem[] = [];
    for (const it of form.items) {
      if (!it.product.trim() || !(Number(it.quantity) > 0)) return setError("Each product needs a name and a quantity.");
      if (it.mode === "manual" && !(Number(it.life) > 0)) return setError(`Please enter how long ${it.product} stays fresh.`);
      const known = products.find((p) => p.name.toLowerCase() === it.product.trim().toLowerCase());
      items.push({ product: it.product.trim(), quantity: Number(it.quantity), unit: it.unit, shelfLife: it.mode === "manual" ? `${it.life} ${it.lifeUnit}` : known ? `${known.shelfLifeDays} days` : "being looked up" });
    }
    const order: NewOrder = { shop: form.shop.trim(), pickup, drop: form.drop.trim(), items, deliverFrom: form.from, deliverUntil: form.until, packedOn: form.packedOn };
    await api.addOrder(order);
    setForm(emptyForm());
    await state.reload();
  }

  return (
    <AsyncView state={state}>{({ orders, products }) => (
      <>
        <PageHeader title="Step 1 · Add today's orders" subtitle="One entry per delivery. A delivery can carry several products."
          actions={<><Button variant="secondary">Upload a list (Excel or CSV)</Button><LinkButton to="/trucks">Next: check trucks</LinkButton></>} />
        <div className="split">
          <div className="side" style={{ flexBasis: 400 }}>
            <Card label="New order">
              <div className="stack">
                <h2>New order</h2>
                <div className="section-label">Where</div>
                <Field label="Pick-up location">{(id) => (
                  <Select id={id} value={form.pickupChoice} onChange={(e) => set("pickupChoice", e.target.value)}><option value={DEPOT}>{DEPOT} (your depot)</option><option value="other">Another address</option></Select>
                )}</Field>
                {form.pickupChoice === "other" && <Field label="Pick-up address">{(id) => <TextInput id={id} placeholder="e.g. KR Market, Bengaluru" value={form.pickupAddress} onChange={(e) => set("pickupAddress", e.target.value)} />}</Field>}
                <Field label="Deliver to (shop or customer)">{(id) => <TextInput id={id} placeholder="e.g. Fresh Mart" value={form.shop} onChange={(e) => set("shop", e.target.value)} />}</Field>
                <Field label="Drop location" hint="Type an address or area.">{(id) => <TextInput id={id} placeholder="e.g. Koramangala" value={form.drop} onChange={(e) => set("drop", e.target.value)} />}</Field>

                <div className="section-label">What</div>
                <datalist id="product-names">{products.map((p) => <option key={p.name} value={p.name} />)}</datalist>
                {form.items.map((it, i) => (
                  <div key={i} className="stack-sm" style={{ border: "1px solid var(--ice-300)", borderRadius: "var(--radius)", padding: 12 }}>
                    <div className="row-between"><span className="strong">Product {i + 1}</span>{form.items.length > 1 && <Button variant="secondary" onClick={() => set("items", form.items.filter((_, n) => n !== i))}>Remove</Button>}</div>
                    <Field label="Product">{(id) => <TextInput id={id} list="product-names" placeholder="e.g. Fresh fish" value={it.product} onChange={(e) => setItem(i, { product: e.target.value })} />}</Field>
                    <div className="grid-2">
                      <Field label="Quantity">{(id) => <TextInput id={id} type="number" min={1} placeholder="e.g. 20" value={it.quantity} onChange={(e) => setItem(i, { quantity: e.target.value })} />}</Field>
                      <Field label="Unit">{(id) => <Select id={id} value={it.unit} onChange={(e) => setItem(i, { unit: e.target.value as Unit })}>{UNITS.map((u) => <option key={u}>{u}</option>)}</Select>}</Field>
                    </div>
                    <span className="field__label" style={{ marginBottom: 0 }}>How long it stays fresh</span>
                    <Segmented label="Shelf life" value={it.mode} onChange={(mode) => setItem(i, { mode })} options={[{ value: "auto", label: "Find it for me" }, { value: "manual", label: "I will enter it" }]} />
                    {it.mode === "auto" ? <ProductInfo name={it.product} products={products} /> : (
                      <div className="grid-2">
                        <Field label="Stays fresh for">{(id) => <TextInput id={id} type="number" min={1} placeholder="e.g. 5" value={it.life} onChange={(e) => setItem(i, { life: e.target.value })} />}</Field>
                        <Field label="Unit">{(id) => <Select id={id} value={it.lifeUnit} onChange={(e) => setItem(i, { lifeUnit: e.target.value as "days" | "hours" })}><option>days</option><option>hours</option></Select>}</Field>
                      </div>
                    )}
                  </div>
                ))}
                <Button variant="secondary" onClick={() => set("items", [...form.items, emptyItem()])}>Add another product to this delivery</Button>
                <Field label="Packed or harvested on" hint="Older stock is delivered first.">{(id) => <TextInput id={id} type="date" value={form.packedOn} onChange={(e) => set("packedOn", e.target.value)} />}</Field>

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
                    <div style={{ flex: "1 1 220px" }}><div className="strong">{o.shop}</div><div className="muted small">{o.pickup} to {o.drop}</div></div>
                    <div style={{ flex: "1 1 220px" }}>{o.items.map((it) => <div key={it.product}>{it.product} · {it.quantity} {it.unit} <span className="muted small">· fresh for {it.shelfLife}</span></div>)}</div>
                    <div style={{ flex: "0 1 120px" }}>{o.deliverFrom} to {o.deliverUntil}</div>
                    <Button variant="secondary" onClick={() => void api.removeOrder(o.id).then(state.reload)}>Remove</Button>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      </>
    )}</AsyncView>
  );
}
