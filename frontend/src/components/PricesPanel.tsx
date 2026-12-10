import { useEffect, useState } from "react";
import { api } from "@/api";
import type { Prices } from "@/api/types";
import { canChange, useWho } from "@/lib/session";
import { Button, Field, Notice, Panel, TextInput } from "./ui";

type Key = "perKm" | "perLateMinute" | "perCrate";
const FIELDS: { key: Key; label: string; hint: string }[] = [
  { key: "perKm", label: "Running a truck, ₹ per km", hint: "Fuel, driver and upkeep" },
  { key: "perLateMinute", label: "A late delivery, ₹ per minute", hint: "What lateness costs you with the shops" },
  { key: "perCrate", label: "Goods, ₹ per crate", hint: "What a crate of goods is worth on average" },
];

/**
 * The office's own prices. Nothing is priced unless the office enters it: without all three, the screens show km, minutes
 * late and freshness lost, and no ₹ amounts. Entered prices also steer how the routes are chosen.
 */
export function PricesPanel({ onSaved }: { onSaved: () => void }) {
  const may = canChange(useWho());
  const [values, setValues] = useState<Record<Key, string>>({ perKm: "", perLateMinute: "", perCrate: "" });
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    api.getPrices().then((p: Prices) => setValues({ perKm: text(p.perKm), perLateMinute: text(p.perLateMinute), perCrate: text(p.perCrate) })).catch(() => {});
  }, []);
  const entered = FIELDS.filter((f) => values[f.key].trim() !== "").length;

  async function save(clear = false) {
    const body: Prices = { perKm: null, perLateMinute: null, perCrate: null };
    for (const f of FIELDS) {
      const raw = clear ? "" : values[f.key].trim().replace(/,/g, "");
      if (raw === "") { body[f.key] = null; continue; }
      const n = Number(raw);
      if (!Number.isFinite(n) || n < 0) return setMessage({ tone: "error", text: `“${f.label}” must be a number, 0 or more.` });
      body[f.key] = n;
    }
    setBusy(true); setMessage(null);
    try {
      const p = await api.setPrices(body);
      setValues({ perKm: text(p.perKm), perLateMinute: text(p.perLateMinute), perCrate: text(p.perCrate) });
      setMessage({ tone: "ok", text: clear ? "Prices cleared. No ₹ amounts are shown." : "Saved. The plan is made again with these prices." });
      onSaved();
    } catch (e) { setMessage({ tone: "error", text: (e as Error).message }); }
    setBusy(false);
  }

  return (
    <Panel title="Your prices (optional)" actions={<Button variant="secondary" small onClick={() => setOpen(!open)}>{open ? "Close" : entered ? "Change" : "Enter prices"}</Button>}>
      <p className="muted small" style={{ margin: 0 }}>
        {entered === 3 ? "Costs are shown in ₹ with your prices, and the routes are chosen with them."
          : "No prices are built in. Without them the app shows km, minutes late and freshness lost. Enter all three to see costs in ₹."}
      </p>
      {open && (
        <div className="stack-sm" style={{ marginTop: 12 }}>
          <div className="grid-prices">
            {FIELDS.map((f) => (
              <Field key={f.key} label={f.label} hint={f.hint}>
                {(id) => <TextInput id={id} inputMode="decimal" placeholder="Not set" disabled={!may || busy} value={values[f.key]}
                  onChange={(e) => { setValues({ ...values, [f.key]: e.target.value }); setMessage(null); }} />}
              </Field>
            ))}
          </div>
          {message && <Notice tone={message.tone}>{message.text}</Notice>}
          {may && (
            <div className="row-tight">
              <Button disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save prices"}</Button>
              {entered > 0 && <Button variant="secondary" disabled={busy} onClick={() => void save(true)}>Clear all</Button>}
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

const text = (n: number | null | undefined) => (n === null || n === undefined ? "" : String(n));
