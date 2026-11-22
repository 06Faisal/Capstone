import { useEffect, useState } from "react";
import { api } from "@/api";
import type { Category, CheckItem, CheckLine, CheckResult, Meta, NewOrder, Order, OrderItem, OrderView, Product, Traits, Unit } from "@/api/types";
import { AsyncView, Button, Checkbox, Field, LinkButton, Notice, PageHeader, Pager, Panel, Select, Tabs, Tag, TextInput } from "@/components/ui";
import { ordersFromCsv } from "@/lib/csvOrders";
import { addDays, dayMinutes, dayText, localDate, halfLifeText } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import { usePage } from "@/lib/usePage";

const DEPOT = "depot";
/** Where the app found an address, in Google Maps, so a wrong match is seen before the trucks leave. */
const mapLink = ([lat, lng]: [number, number]) => `https://www.google.com/maps/search/?api=1&query=${lat},${lng}`;
const findProduct = (name: string, products: Product[]) => products.find((p) => p.name.toLowerCase() === name.trim().toLowerCase());

/** One product line in the form. Numbers are kept as typed text until the order is added. */
type ItemDraft = {
  product: string; category: Category | ""; quantity: string; unit: Unit;
  life: string; lifeUnit: "days" | "hours"; minC: string; maxC: string;
  /** True once the user changed a value the product list had filled in. */
  edited: boolean;
  /** For a product not in the list yet: its properties, suggested (by Gemini or from its kind) and then checked by the user. */
  traits: Traits | null; traitsFrom: "ai" | "default" | "entered" | "";
};
const NO_TRAITS: Traits = { strongOdour: false, absorbsOdour: false, ethyleneProducer: false, ethyleneSensitive: false, rawMeatOrFish: false, readyToEat: false, medicine: false };
const TRAIT_LABELS: [keyof Traits, string][] = [["strongOdour", "Gives off a strong smell"], ["absorbsOdour", "Picks up smells"], ["ethyleneProducer", "Gives off ripening gas"],
  ["ethyleneSensitive", "Spoiled by ripening gas"], ["rawMeatOrFish", "Raw meat or fish"], ["readyToEat", "Eaten without cooking"], ["medicine", "Medicine or vaccine"]];
const emptyItem = (): ItemDraft => ({ product: "", category: "", quantity: "", unit: "kg", life: "", lifeUnit: "days", minC: "", maxC: "", edited: false, traits: null, traitsFrom: "" });
const emptyForm = () => ({ pickupChoice: DEPOT as string, pickupAddress: "", collectFrom: "", collectUntil: "", shop: "", drop: "", from: "08:00", until: "11:00", packedOn: localDate(), deliverAnyway: false, items: [emptyItem()],
  /** The day to deliver on; "" for today. */
  deliverOn: "" });
/** How far ahead orders may be entered: the server's MAX_DAYS_AHEAD. */
const DAYS_AHEAD = 30;

/** An order already added, put back into the form so it can be changed. */
function formFromOrder(o: Order, depotName: string): ReturnType<typeof emptyForm> {
  const items = o.items.map((it): ItemDraft => {
    const life = it.halfLifeHours % 24 === 0 ? { life: String(it.halfLifeHours / 24), lifeUnit: "days" as const } : { life: String(it.halfLifeHours), lifeUnit: "hours" as const };
    return { product: it.product, category: it.category, quantity: String(it.quantity), unit: it.unit, ...life, minC: String(it.storageMinC), maxC: String(it.storageMaxC), edited: it.source === "entered", traits: null, traitsFrom: "" };
  });
  const atDepot = o.pickup === depotName || depotName.toLowerCase().startsWith(o.pickup.trim().toLowerCase());
  return { pickupChoice: atDepot ? DEPOT : "other", pickupAddress: atDepot ? "" : o.pickup, collectFrom: o.collectFrom ?? "", collectUntil: o.collectUntil ?? "", shop: o.shop, drop: o.drop, from: o.deliverFrom, until: o.deliverUntil,
    packedOn: o.packedOn, deliverAnyway: o.deliverAnyway ?? false, items, deliverOn: o.deliverOn ?? "" };
}

/** Share of freshness left when the trucks leave (the depot's dispatch time on the delivery day), from the packing date and half-life: the same model the planner uses. */
function freshnessAtDispatch(packedOn: string, halfLifeHours: number, dispatchTime: string, day: string): number {
  const packed = new Date(`${packedOn}T00:00:00`);
  const dispatch = new Date(`${day}T${dispatchTime}:00`);
  const hours = Math.max(0, (dispatch.getTime() - packed.getTime()) / 3_600_000);
  return Math.pow(0.5, hours / halfLifeHours);
}

/** Fills a line from the product list. */
function fromList(p: Product, typed: string): ItemDraft {
  const life = p.halfLifeHours % 24 === 0 ? { life: String(p.halfLifeHours / 24), lifeUnit: "days" as const } : { life: String(p.halfLifeHours), lifeUnit: "hours" as const };
  return { product: typed, category: p.category, quantity: "", unit: p.defaultUnit, ...life, minC: String(p.storageMinC), maxC: String(p.storageMaxC), edited: false, traits: null, traitsFrom: "" };
}

const num = (v: string) => (v.trim() === "" ? NaN : Number(v));

/** The same limits the server enforces (backend/app/config.py), checked here first so the message appears at once. */
const LIMITS = { quantity: 100_000, minC: -90, maxC: 40, lifeHours: 5 * 365 * 24, items: 20, name: 80, address: 200 };

/** Turns a form line into an order line, or explains what is missing. */
function toOrderItem(it: ItemDraft, products: Product[]): OrderItem | string {
  const name = it.product.trim();
  if (!name) return "Each product needs a name.";
  if (!(num(it.quantity) > 0) || num(it.quantity) > LIMITS.quantity) return `Enter how much ${name} to deliver: a number above 0, up to ${LIMITS.quantity.toLocaleString("en-IN")}.`;
  if (!it.category) return `Choose what kind of product ${name} is.`;
  const lifeHours = num(it.life) * (it.lifeUnit === "days" ? 24 : 1);
  if (!(lifeHours >= 1) || lifeHours > LIMITS.lifeHours) return `Enter how long ${name} stays fresh: at least 1 hour and at most 5 years.`;
  const minC = num(it.minC), maxC = num(it.maxC);
  if (Number.isNaN(minC) || Number.isNaN(maxC)) return `Enter the storage temperature for ${name}.`;
  if (minC < LIMITS.minC || maxC > LIMITS.maxC) return `The storage temperature for ${name} must be between ${LIMITS.minC} and ${LIMITS.maxC} °C.`;
  if (minC > maxC) return `For ${name}, the lowest temperature must not be above the highest.`;
  const known = findProduct(name, products);
  return { product: known?.name ?? name, category: it.category, quantity: num(it.quantity), unit: it.unit, halfLifeHours: lifeHours,
    storageMinC: minC, storageMaxC: maxC, source: known && !it.edited ? "list" : "entered" };
}

/** The lines the backend can check: those with a kind and both temperatures filled in. */
const checkable = (items: ItemDraft[]): (CheckItem | null)[] =>
  items.map((it) => (it.category && !Number.isNaN(num(it.minC)) && !Number.isNaN(num(it.maxC))
    ? { product: it.product.trim() || "this product", category: it.category, storageMinC: num(it.minC), storageMaxC: num(it.maxC), traits: it.traits } : null));

/** Asks the backend which truck each line needs and what clashes, shortly after the user stops typing. */
function useCheck(items: ItemDraft[]) {
  const [result, setResult] = useState<{ lines: (CheckLine | undefined)[]; clashes: string[] }>({ lines: [], clashes: [] });
  const key = JSON.stringify(checkable(items));
  useEffect(() => {
    const wanted = JSON.parse(key) as (CheckItem | null)[];
    const sent = wanted.filter((x): x is CheckItem => x !== null);
    if (!sent.length) { setResult({ lines: [], clashes: [] }); return; }
    let live = true;
    const timer = setTimeout(() => {
      void api.check(sent).then((r: CheckResult) => {
        if (!live) return;
        let k = 0;
        setResult({ lines: wanted.map((x) => (x ? r.lines[k++] : undefined)), clashes: r.clashes });
      }).catch(() => live && setResult({ lines: [], clashes: [] }));
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [key]);
  return result;
}

interface LineProps { it: ItemDraft; index: number; count: number; products: Product[]; meta: Meta; check?: CheckLine; onChange: (next: ItemDraft) => void; onRemove: () => void }

function ProductLine({ it, index, count, products, meta, check, onChange, onRemove }: LineProps) {
  const known = it.product.trim() ? findProduct(it.product, products) : undefined;
  const edit = (patch: Partial<ItemDraft>) => onChange({ ...it, ...patch, edited: true });
  // A new product: ask once for its properties when its name and kind are known, unless the user already set them.
  const askKey = !known && it.product.trim() && it.category && it.traitsFrom !== "entered" ? `${it.product.trim().toLowerCase()}|${it.category}` : "";
  const [asked, setAsked] = useState("");
  useEffect(() => {
    if (!askKey || askKey === asked) return;
    const timer = setTimeout(() => {
      setAsked(askKey);
      void api.suggestTraits(it.product.trim(), it.category as Category).then((s) => {
        const { source, ...traits } = s;
        onChange({ ...it, traits, traitsFrom: source === "ai" ? "ai" : "default" });
      }).catch(() => onChange({ ...it, traits: it.traits ?? NO_TRAITS, traitsFrom: "default" }));
    }, 600);
    return () => clearTimeout(timer);
  }, [askKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const truck = check?.truckType ? meta.truckTypes.find((t) => t.id === check.truckType)?.label : undefined;
  const apart = check?.keepApart ?? [];
  // One line per reason: "Kept apart from A, B, C and 4 more: reason."
  const byReason = [...new Set(apart.map((a) => a.reason))].map((reason) => {
    const names = apart.filter((a) => a.reason === reason).map((a) => a.product);
    return { reason, text: names.length > 3 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ") };
  });

  return (
    <div className="fieldset">
      <div className="row-between"><span className="strong">Product {index + 1}</span>{count > 1 && <Button variant="ghost" small onClick={onRemove}>Remove</Button>}</div>

      <Field label="Product name" hint={!it.product.trim() ? "Suggestions from your product list appear as you type." : known ? "In your product list. The details are filled in; change any that differ." : "New product. Its details are saved to your product list for next time."}>{(id) => (
        <TextInput id={id} list="product-names" maxLength={LIMITS.name} placeholder="Alphonso mango" value={it.product}
          onChange={(e) => { const typed = e.target.value; const p = findProduct(typed, products); onChange(p ? fromList(p, typed) : { ...it, product: typed, edited: true }); }} />
      )}</Field>

      <div className="grid-2">
        <Field label="Quantity">{(id) => <TextInput id={id} type="number" inputMode="decimal" min={0} max={LIMITS.quantity} step="any" placeholder="20" value={it.quantity} onChange={(e) => onChange({ ...it, quantity: e.target.value })} />}</Field>
        <Field label="Unit">{(id) => <Select id={id} value={it.unit} onChange={(e) => onChange({ ...it, unit: e.target.value as Unit })}>{meta.units.map((u) => <option key={u}>{u}</option>)}</Select>}</Field>
      </div>

      <Field label="Kind of product" hint="Decides what it may travel with.">{(id) => (
        <Select id={id} value={it.category} onChange={(e) => edit({ category: e.target.value as Category })}><option value="">Choose…</option>{meta.categories.map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}</Select>
      )}</Field>

      <div className="grid-2">
        <Field label="Freshness halves after" hint="How long, kept at its storage temperature, until the product has lost half its freshness.">{(id) => <TextInput id={id} type="number" inputMode="decimal" min={0} step="any" placeholder="5" value={it.life} onChange={(e) => edit({ life: e.target.value })} />}</Field>
        <Field label="In">{(id) => <Select id={id} value={it.lifeUnit} onChange={(e) => edit({ lifeUnit: e.target.value as "days" | "hours" })}><option>days</option><option>hours</option></Select>}</Field>
      </div>
      <div className="grid-2">
        <Field label="Keep at least (°C)">{(id) => <TextInput id={id} type="number" inputMode="decimal" min={LIMITS.minC} max={LIMITS.maxC} step="any" placeholder="2" value={it.minC} onChange={(e) => edit({ minC: e.target.value })} />}</Field>
        <Field label="Keep at most (°C)">{(id) => <TextInput id={id} type="number" inputMode="decimal" min={LIMITS.minC} max={LIMITS.maxC} step="any" placeholder="8" value={it.maxC} onChange={(e) => edit({ maxC: e.target.value })} />}</Field>
      </div>

      {!known && it.traits && (
        <div className="stack-sm">
          <div className="row-between"><span className="field__label" style={{ margin: 0 }}>What it is like</span>
            <span className="muted small">{it.traitsFrom === "ai" ? "Suggested by Gemini. Check them." : it.traitsFrom === "default" ? "Usual for this kind. Check them." : "Set by you."}</span></div>
          <div className="traits">
            {TRAIT_LABELS.map(([k, label]) => (
              <Checkbox key={k} checked={it.traits![k]} onChange={(v) => onChange({ ...it, traits: { ...it.traits!, [k]: v }, traitsFrom: "entered", edited: true })}>{label}</Checkbox>
            ))}
          </div>
          <span className="field__hint" style={{ margin: 0 }}>Decides what it may share a truck with, for example raw fish never travels with milk.</span>
        </div>
      )}

      {check?.problem && <Notice tone="warn">{check.problem} Check the storage temperatures.</Notice>}
      {truck && (
        <div className="small stack-sm">
          <div className="row-tight"><span className="muted">Travels in a</span><Tag>{truck}</Tag></div>
          {byReason.map((r) => <div key={r.reason} className="muted">Kept apart from {r.text}: {r.reason}.</div>)}
        </div>
      )}
    </div>
  );
}

const ORDERS_PER_PAGE = 12;
const BULK_SIZE = 10;  // the server's BULK_ORDERS

/** Today's orders, or those for later days, a page at a time. */
function OrderList({ orders: all, today, editingId, onEdit, onRemove }: { orders: OrderView[]; today: string; editingId?: string; onEdit: (o: OrderView) => void; onRemove: (o: OrderView) => void }) {
  const [which, setWhich] = useState<"today" | "later">("today");
  const later = all.filter((o) => !o.due);
  const orders = which === "today" ? all.filter((o) => o.due) : later;
  const { rows, pager } = usePage(orders, ORDERS_PER_PAGE);
  return (
    <Panel title="Orders" actions={<Tabs label="Which orders" value={which} onChange={setWhich}
      options={[{ value: "today", label: `Today (${all.length - later.length})` }, { value: "later", label: `Later days (${later.length})` }]} />} flush>
      {orders.length === 0 ? <p className="empty">{which === "today" ? "No orders for today yet. Add the first one with the form, or upload a list." : "No orders for later days. Choose a later day under Deliver on in the form."}</p> : (
        <>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Deliver to</th><th>Products</th><th /></tr></thead>
              <tbody>
                {rows.map((o) => (
                  <tr key={o.id} aria-selected={editingId === o.id}>
                    <td>
                      <div className="strong">{o.shop}</div><div className="muted small">{o.drop}</div>
                      {o.position && <a className="sig-link small" href={mapLink(o.position)} target="_blank" rel="noopener noreferrer" title="Where the app found this address. If it is wrong, add the area or town to the address.">Check on map</a>}
                      <div className="small num">{o.due ? "" : `${dayText(o.deliverOn ?? today)}, `}{o.deliverFrom} to {o.deliverUntil}</div>
                      {o.carriedOver && <Tag tone="warn">Carried over from {dayText(o.deliverOn ?? today)}</Tag>}
                      {o.position === null && <div className="text-danger small">This place was not found on the map.</div>}
                      {o.deliverAnyway && <Tag tone="warn">Deliver anyway</Tag>}
                      {!o.deliveredAt && o.truckIds.length > 0 && <div className="muted small">On {o.truckIds.join(" and ")}</div>}
                    </td>
                    <td>{o.items.map((it) => (
                      <div key={it.product} className="order-item"><span>{it.product}</span> <span className="strong nowrap">{it.quantity} {it.unit}</span>
                        <div className="muted small">{it.storageMinC} to {it.storageMaxC} °C · halves after {halfLifeText(it.halfLifeHours)}</div></div>
                    ))}</td>
                    <td className="right nowrap">{o.deliveredAt
                      ? <Tag tone="ok">Delivered {o.deliveredAt}</Tag>
                      : <><Button variant="secondary" small onClick={() => onEdit(o)}>Edit</Button> <Button variant="ghost" small onClick={() => onRemove(o)}>Remove</Button></>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager {...pager} noun="orders" />
        </>
      )}
    </Panel>
  );
}

export function OrdersPage() {
  const state = useAsync(async () => { const [orders, products, meta] = await Promise.all([api.getOrders(), api.getProducts(), api.getMeta()]); return { orders, products, meta }; });
  const [form, setForm] = useState(emptyForm);
  const check = useCheck(form.items);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<Order | null>(null);
  const set = <K extends keyof ReturnType<typeof emptyForm>>(key: K, value: ReturnType<typeof emptyForm>[K]) => { setForm((f) => ({ ...f, [key]: value })); setError(""); setSaved(""); };

  async function upload(file: File, products: Product[], depotName: string, dayStartsAt: string) {
    if (file.size > 1_000_000) return setError("That file is larger than 1 MB. Split it into smaller lists.");
    const { orders, problems } = ordersFromCsv(await file.text(), products, depotName, localDate(), dayStartsAt);
    if (orders.length > 300) return setError("A list can hold at most 300 deliveries, a full day. Split it into smaller lists.");
    setBusy(true);
    let added = 0;
    // Sent in groups: one request per group keeps within the request limits, and new addresses are looked up a few at a time.
    for (let i = 0; i < orders.length; i += BULK_SIZE) {
      const group = orders.slice(i, i + BULK_SIZE);
      setSaved(`Adding orders ${i + 1}–${i + group.length} of ${orders.length}…`);
      try { const r = await api.addOrders(group); added += r.added; problems.push(...r.problems); }
      catch (e) { problems.push(`${group.map((o) => o.shop).join(", ")}: ${(e as Error).message}`); }
    }
    setBusy(false);
    setSaved(added ? `${added} order${added > 1 ? "s" : ""} added from ${file.name}.` : "");
    setError(problems.slice(0, 8).join(" ") + (problems.length > 8 ? ` And ${problems.length - 8} more rows with problems.` : ""));
    if (added) await state.reload();
  }

  async function addOrder(products: Product[], depotName: string, dayStartsAt: string) {
    const pickup = form.pickupChoice === "other" ? form.pickupAddress.trim() : depotName;
    if (!pickup || !form.shop.trim() || !form.drop.trim()) return setError("Fill in the pick-up location, who to deliver to and the drop location.");
    // Times count from when the operating day starts, so a night window such as 22:00 to 02:00 is in order (as on the server).
    if (!form.from || !form.until || dayMinutes(form.from, dayStartsAt) >= dayMinutes(form.until, dayStartsAt))
      return setError(`The delivery must start before it ends. A window may run past midnight (22:00 to 02:00), but not past ${dayStartsAt}, when the next day starts.`);
    if (!form.packedOn) return setError("Enter the date the goods were packed.");
    const items: OrderItem[] = [];
    for (const it of form.items) { const r = toOrderItem(it, products); if (typeof r === "string") return setError(r); items.push(r); }
    if (new Set(items.map((it) => it.product.toLowerCase())).size !== items.length) return setError("The same product is listed twice. Add the quantities together in one line.");
    const elsewhere = form.pickupChoice === "other";
    if (form.deliverOn && form.packedOn > form.deliverOn) return setError("The goods must be packed on or before the day they are delivered.");
    const order: NewOrder = { shop: form.shop.trim(), pickup, drop: form.drop.trim(), items, deliverFrom: form.from, deliverUntil: form.until, packedOn: form.packedOn, deliverAnyway: form.deliverAnyway,
      deliverOn: form.deliverOn || null,
      collectFrom: elsewhere && form.collectFrom ? form.collectFrom : null, collectUntil: elsewhere && form.collectUntil ? form.collectUntil : null };
    const newOnes = items.filter((it) => !findProduct(it.product, products));
    setBusy(true);
    try {
      if (editing) await api.updateOrder(editing.id, order); else await api.addOrder(order);
      // New products are saved after the order is accepted, so next time their details fill in by themselves.
      await Promise.all(newOnes.map((it) => {
        const draft = form.items.find((d) => d.product.trim().toLowerCase() === it.product.toLowerCase());
        const traitsSource = draft?.traitsFrom === "ai" ? "ai" : draft?.traitsFrom === "default" ? "default" : "entered";
        return api.addProduct({ name: it.product, category: it.category, storageMinC: it.storageMinC, storageMaxC: it.storageMaxC, halfLifeHours: it.halfLifeHours, defaultUnit: it.unit,
          ...(draft?.traits ?? NO_TRAITS), traitsSource }).catch(() => undefined);
      }));
    } catch (e) {
      setBusy(false);
      return setError((e as Error).message);
    }
    setBusy(false);
    setForm(emptyForm());
    setSaved(`Order for ${order.shop} ${editing ? "changed" : "added"}${order.deliverOn ? `, for ${dayText(order.deliverOn)}` : ""}.${newOnes.length ? ` ${newOnes.map((n) => n.product).join(", ")} saved to your product list.` : ""}`);
    setEditing(null);
    await state.reload();
  }

  function startEdit(o: Order, depotName: string) {
    setEditing(o); setForm(formFromOrder(o, depotName)); setError(""); setSaved("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  function stopEdit() { setEditing(null); setForm(emptyForm()); setError(""); }

  async function remove(id: string, shop: string) {
    if (!window.confirm(`Remove the order for ${shop}?`)) return;
    try { await api.removeOrder(id); setSaved(`Order for ${shop} removed.`); setError(""); } catch (e) { setError((e as Error).message); }
    await state.reload();
  }

  return (
    <AsyncView state={state}>{({ orders, products, meta }) => {
      const clashes = check.clashes;
      const stale = form.items.flatMap((it) => {
        const lifeHours = num(it.life) * (it.lifeUnit === "days" ? 24 : 1);
        if (!it.product.trim() || !(lifeHours >= 1) || !form.packedOn) return [];
        const q = freshnessAtDispatch(form.packedOn, lifeHours, meta.dispatchTime, form.deliverOn || meta.date);
        return q < 0.7 ? [`${it.product.trim()} (about ${Math.round(q * 100)}% left)`] : [];
      });
      return (
        <>
          <PageHeader title="Orders" subtitle="Today's deliveries and those entered for later days. Delivered orders move to the History at the end of the day, or when the day is planned again."
            actions={<><label className="btn btn--secondary" title="Columns: shop, drop, product, quantity, unit, deliver_from, deliver_until, packed_on, and optionally deliver_on (2026-11-24). Save an Excel sheet as CSV first.">
              Upload a list (CSV)
              <input type="file" accept=".csv,text/csv" hidden disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void upload(f, products, meta.depotName, meta.dayStartsAt); }} />
            </label><LinkButton to="/trucks">Check trucks</LinkButton></>} />
          {saved && <Notice tone="ok">{saved}</Notice>}
          <div className="split split--even">
            <Panel title={editing ? `Edit order: ${editing.shop}` : "New order"} actions={editing ? <Button variant="ghost" small onClick={stopEdit}>Cancel</Button> : undefined}>
              <form className="stack" noValidate onSubmit={(e) => { e.preventDefault(); void addOrder(products, meta.depotName, meta.dayStartsAt); }}>
                <div className="form-section">Where</div>
                <Field label="Pick-up location">{(id) => (
                  <Select id={id} value={form.pickupChoice} onChange={(e) => set("pickupChoice", e.target.value)}><option value={DEPOT}>{meta.depotName} (your depot)</option><option value="other">Another address</option></Select>
                )}</Field>
                {form.pickupChoice === "other" && <>
                  <Field label="Pick-up address">{(id) => <TextInput id={id} maxLength={LIMITS.address} placeholder="KR Market, Bengaluru" value={form.pickupAddress} onChange={(e) => set("pickupAddress", e.target.value)} />}</Field>
                  <div className="grid-2">
                    <Field label="Can be collected from" hint="Optional: the supplier's hours.">{(id) => <TextInput id={id} type="time" value={form.collectFrom} onChange={(e) => set("collectFrom", e.target.value)} />}</Field>
                    <Field label="Collected by">{(id) => <TextInput id={id} type="time" value={form.collectUntil} onChange={(e) => set("collectUntil", e.target.value)} />}</Field>
                  </div>
                </>}
                <Field label="Deliver to" hint="The shop, hospital or customer.">{(id) => <TextInput id={id} maxLength={LIMITS.name} placeholder="Fresh Mart" value={form.shop} onChange={(e) => set("shop", e.target.value)} />}</Field>
                <Field label="Drop location" hint="An address or area.">{(id) => <TextInput id={id} maxLength={LIMITS.address} placeholder="Koramangala" value={form.drop} onChange={(e) => set("drop", e.target.value)} />}</Field>

                <div className="form-section">What</div>
                <datalist id="product-names">{products.map((p) => <option key={p.name} value={p.name} />)}</datalist>
                {form.items.map((it, i) => (
                  <ProductLine key={i} it={it} index={i} count={form.items.length} products={products} meta={meta} check={check.lines[i]}
                    onChange={(next) => set("items", form.items.map((x, n) => (n === i ? next : x)))}
                    onRemove={() => set("items", form.items.filter((_, n) => n !== i))} />
                ))}
                {clashes.length > 0 && <Notice tone="warn">These should not travel together: {clashes.join(" ")} Pack them in separate sealed boxes or split the delivery.</Notice>}
                {form.items.length < LIMITS.items && <Button variant="secondary" onClick={() => set("items", [...form.items, emptyItem()])}>Add another product</Button>}
                <Field label="Packed, harvested or made on" hint="Older stock is delivered first.">{(id) => <TextInput id={id} type="date" max={form.deliverOn || meta.date} value={form.packedOn} onChange={(e) => set("packedOn", e.target.value)} />}</Field>

                <div className="form-section">When</div>
                <Field label="Deliver on" hint={`Today, or up to ${DAYS_AHEAD} days ahead. Orders for a later day wait and are planned on that day.`}>{(id) => (
                  <TextInput id={id} type="date" min={editing?.deliverOn && editing.deliverOn < meta.date ? editing.deliverOn : meta.date} max={addDays(meta.date, DAYS_AHEAD)} value={form.deliverOn || meta.date}
                    onChange={(e) => set("deliverOn", e.target.value === meta.date ? "" : e.target.value)} />
                )}</Field>
                <div className="grid-2">
                  <Field label="Deliver from">{(id) => <TextInput id={id} type="time" value={form.from} onChange={(e) => set("from", e.target.value)} />}</Field>
                  <Field label="Deliver until">{(id) => <TextInput id={id} type="time" value={form.until} onChange={(e) => set("until", e.target.value)} />}</Field>
                </div>
                {stale.length > 0 && (
                  <Notice tone="warn">
                    <div className="stack-sm">
                      <span><b>Freshness already low.</b> {stale.join(", ")} when the trucks leave. Shops usually refuse goods below 70%, so this is left out of the plan unless you choose otherwise.</span>
                      <Checkbox checked={form.deliverAnyway} onChange={(v) => set("deliverAnyway", v)}>Deliver anyway</Checkbox>
                    </div>
                  </Notice>
                )}
                {error && <Notice tone="error">{error}</Notice>}
                <Button type="submit" disabled={busy}>{busy ? "Saving…" : editing ? "Save changes" : "Add order"}</Button>
              </form>
            </Panel>
            <OrderList orders={orders} today={meta.date} editingId={editing?.id} onEdit={(o) => startEdit(o, meta.depotName)} onRemove={(o) => void remove(o.id, o.shop)} />
          </div>
        </>
      );
    }}</AsyncView>
  );
}
