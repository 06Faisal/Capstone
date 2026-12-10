import { useState } from "react";
import { api } from "@/api";
import type { NewOrder, Plan } from "@/api/types";
import { canChange, useWho } from "@/lib/session";
import { Button, Notice } from "./ui";

/** Goods that lost too much freshness before leaving the depot: held back until the office decides to deliver them anyway. */
export function StaleNotice({ plan, onChanged }: { plan: Plan; onChanged: () => void }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const may = canChange(useWho());
  const held = plan.stale.filter((s) => !s.planned);
  if (held.length === 0) return null;

  // One decision per order, even when several of its products are too old.
  const byOrder = new Map<string, typeof held>();
  for (const s of held) byOrder.set(s.orderId, [...(byOrder.get(s.orderId) ?? []), s]);

  async function deliverAnyway(orderId: string) {
    setBusy(orderId); setError("");
    try {
      const order = (await api.getOrders()).find((o) => o.id === orderId);
      if (!order) throw new Error("That order was removed.");
      const { id: _id, position: _p, ...rest } = order;
      await api.updateOrder(orderId, { ...(rest as NewOrder), deliverAnyway: true });
      onChanged();
    } catch (e) { setError((e as Error).message); }
    setBusy("");
  }

  async function remove(orderId: string, shop: string) {
    if (!window.confirm(`Remove ${shop}'s order? The goods are too old to deliver; this takes it off the list for good.`)) return;
    setBusy(orderId); setError("");
    try { await api.removeOrder(orderId); onChanged(); } catch (e) { setError((e as Error).message); }
    setBusy("");
  }

  return (
    <Notice tone="warn">
      <div className="stack-sm">
        <b>Freshness already low. These goods are not in the plan yet.</b>
        <span className="muted small">An order not delivered on its day is carried over to the next, and its goods keep ageing. Remove the ones that are no longer wanted.</span>
        {[...byOrder].map(([orderId, items]) => (
          <div key={orderId} className="row-action">
            <span>
              <b>{items[0].shop}:</b>{" "}
              {items.map((s) => `${s.product} has about ${Math.round(s.freshness * 100)}% of its freshness left`).join(", ")}.
              {" "}Shops usually refuse goods below 70%.
            </span>
            {may && (
              <span className="row-tight">
                <Button variant="secondary" small disabled={busy === orderId} onClick={() => void remove(orderId, items[0].shop)}>Remove order</Button>
                <Button variant="accent" small disabled={busy === orderId} onClick={() => void deliverAnyway(orderId)}>{busy === orderId ? "Adding…" : "Deliver anyway"}</Button>
              </span>
            )}
          </div>
        ))}
        {error && <span className="text-danger">{error}</span>}
      </div>
    </Notice>
  );
}
