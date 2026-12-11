import { useState, type FormEvent } from "react";
import { api } from "@/api";
import type { DriverCode, Truck, TruckType, TruckView } from "@/api/types";
import { AsyncView, Button, Checkbox, Field, LinkButton, Notice, PageHeader, Panel, Select, Switch, Tag, TextInput } from "@/components/ui";
import { DRIVER_APP_URL } from "@/lib/sites";
import { useAsync } from "@/lib/useAsync";

/** The same limits the server enforces (backend/app/config.py), checked here first so the message appears at once. */
const MAX_CRATES = 5000;
const TRUCK_NAME = /^[A-Za-z0-9][A-Za-z0-9 ._-]{0,19}$/;
const EMPTY = { id: "", type: "chilled" as TruckType, capacity: "", driver: "", spare: false, base: "" };

export function TrucksPage() {
  const state = useAsync(async () => { const [trucks, meta] = await Promise.all([api.getTrucks(), api.getMeta()]); return { trucks, meta }; });
  const [draft, setDraft] = useState(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);  // the truck being changed, or null when adding one
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState<DriverCode & { driver: string }>();  // a code just made: shown this once

  /** Runs a change, shows what went wrong if it fails, and reloads the list either way. */
  async function change(action: () => Promise<unknown>) {
    setError("");
    try { await action(); } catch (e) { setError((e as Error).message); }
    await state.reload();
  }

  async function addTruck(e: FormEvent) {
    e.preventDefault();
    const id = draft.id.trim();
    const capacity = Number(draft.capacity);
    if (!TRUCK_NAME.test(id)) return setError("Enter a truck name of up to 20 letters, digits, spaces, dots or dashes, for example KA-01-AB-1234.");
    if (!Number.isFinite(capacity) || capacity < 1 || capacity > MAX_CRATES) return setError(`Enter how many crates the truck holds, between 1 and ${MAX_CRATES.toLocaleString("en-IN")}.`);
    setBusy(true);
    try {
      const truck = { id, type: draft.type, capacity, driver: draft.driver.trim() || "Not assigned", spare: draft.spare, base: draft.base.trim() || null };
      await (editing ? api.updateTruck(editing, truck) : api.addTruck(truck));
      setDraft(EMPTY); setEditing(null); setError("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
    await state.reload();
  }
  const startEdit = (t: Truck) => {
    setEditing(t.id); setError("");
    setDraft({ id: t.id, type: t.type, capacity: String(t.capacity), driver: t.driver === "Not assigned" ? "" : t.driver, spare: t.spare, base: t.base ?? "" });
  };
  const cancelEdit = () => { setEditing(null); setDraft(EMPTY); setError(""); };
  const makeCode = (t: TruckView) => {
    if (t.driverSignIn && !window.confirm(`Make a new code for truck ${t.id}? The phone signed in with the old code is signed out.`)) return;
    void change(async () => { setCode({ ...(await api.newDriverCode(t.id)), driver: t.driver }); });
  };
  const stopCode = (t: TruckView) => {
    if (!window.confirm(`Stop the sign-in for truck ${t.id}? Its phone is signed out, and any code not used yet stops working.`)) return;
    setCode(undefined);
    void change(() => api.removeDriverCode(t.id));
  };
  const remove = (t: Truck) => { if (window.confirm(`Remove truck ${t.id}? This cannot be undone.`)) void change(() => api.removeTruck(t.id)); };

  return (
    <AsyncView state={state}>{({ trucks, meta }) => {
      const label = (type: TruckType) => meta.truckTypes.find((t) => t.id === type)?.label ?? type;
      const inUse = trucks.filter((t) => t.availableToday && !t.spare).length;
      const spare = trucks.filter((t) => t.availableToday && t.spare).length;
      return (
        <>
          <PageHeader title="Trucks" subtitle="Switch off any truck that is not available today. The plan uses only the trucks that are on."
            actions={<LinkButton to="/plan">See the plan</LinkButton>} />
          {error && <Notice tone="error">{error}</Notice>}
          {code && <CodeNotice code={code} onClose={() => setCode(undefined)} />}
          <div className="split">
            <Panel title={`${trucks.length} ${trucks.length === 1 ? "truck" : "trucks"}`} actions={<span className="muted small">{inUse} on routes today, {spare} spare at the depot</span>} flush>
              {trucks.length === 0 ? <p className="empty">No trucks yet. Add the first one with the form.</p> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Truck</th><th>Type</th><th className="right">Holds</th><th>Driver, depot and phone</th><th>Today</th><th /></tr></thead>
                    <tbody>
                      {trucks.map((t) => (
                        <tr key={t.id}>
                          <td className="nowrap"><span className="row-tight"><span className="strong">{t.id}</span>{t.spare && <Tag>Spare</Tag>}</span></td>
                          <td className="nowrap">{label(t.type)}</td>
                          <td className="right nowrap">{t.capacity.toLocaleString("en-IN")} crates</td>
                          <td>
                            {t.driver}<div className="muted small">{t.base ?? meta.depotName}</div>
                            <div className="row-tight small" style={{ marginTop: 4 }}>
                              {t.codeWaitingUntil ? <Tag tone="warn">Code waiting until {t.codeWaitingUntil}</Tag> : t.driverSignIn ? <Tag tone="ok">Phone signed in</Tag> : <span className="muted">No phone yet</span>}
                              <button type="button" className="sig-link nowrap" onClick={() => makeCode(t)}>{t.driverSignIn ? "New code" : "Make code"}</button>
                              {(t.driverSignIn || t.codeWaitingUntil) && <button type="button" className="sig-link" onClick={() => stopCode(t)}>Stop</button>}
                            </div>
                          </td>
                          <td><Switch checked={t.availableToday} label={t.availableToday ? "Available" : "Off"} onChange={(v) => void change(() => api.setTruckAvailable(t.id, v))} /></td>
                          <td className="right nowrap"><Button variant="secondary" small onClick={() => startEdit(t)}>Edit</Button> <Button variant="ghost" small onClick={() => remove(t)}>Remove</Button></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
            <Panel title={editing ? `Change truck ${editing}` : "Add a truck"} actions={editing ? <Button variant="ghost" small onClick={cancelEdit}>Cancel</Button> : undefined}>
              <form className="stack" onSubmit={(e) => void addTruck(e)} noValidate>
                <Field label="Truck name or number">{(id) => <TextInput id={id} maxLength={20} placeholder="KA-01-AB-1234" value={draft.id} disabled={Boolean(editing)} onChange={(e) => setDraft({ ...draft, id: e.target.value })} />}</Field>
                <Field label="Type">{(id) => <Select id={id} value={draft.type} onChange={(e) => setDraft({ ...draft, type: e.target.value as TruckType })}>{meta.truckTypes.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</Select>}</Field>
                <Field label="How many crates it holds" hint={`A whole number from 1 to ${MAX_CRATES.toLocaleString("en-IN")}.`}>
                  {(id) => <TextInput id={id} type="number" inputMode="numeric" min={1} max={MAX_CRATES} step={1} placeholder="300" value={draft.capacity} onChange={(e) => setDraft({ ...draft, capacity: e.target.value })} />}
                </Field>
                <Field label="Driver's name" hint="Optional.">{(id) => <TextInput id={id} maxLength={80} value={draft.driver} onChange={(e) => setDraft({ ...draft, driver: e.target.value })} />}</Field>
                <Field label="Starts and ends its day at" hint={`Optional. Leave empty for ${meta.depotName}; otherwise the address of its own depot.`}>
                  {(id) => <TextInput id={id} maxLength={200} placeholder={meta.depotName} value={draft.base} onChange={(e) => setDraft({ ...draft, base: e.target.value })} />}
                </Field>
                <Checkbox checked={draft.spare} onChange={(spare) => setDraft({ ...draft, spare })}>Spare truck. Stays at its depot and is used only when another truck has a problem.</Checkbox>
                <Button type="submit" disabled={busy}>{busy ? "Saving…" : editing ? "Save changes" : "Add truck"}</Button>
              </form>
            </Panel>
          </div>
        </>
      );
    }}</AsyncView>
  );
}

/** A driver's new code, shown once: the server keeps only a hash of it. It works once, for 5 minutes. */
function CodeNotice({ code, onClose }: { code: DriverCode & { driver: string }; onClose: () => void }) {
  const site = `${DRIVER_APP_URL || window.location.origin}/driver`;
  // One tap on this link signs the phone in: the code travels after "#", which never reaches any server's logs.
  const link = `${site}?truck=${encodeURIComponent(code.truckId)}#code=${encodeURIComponent(code.code)}`;
  const message = `Cold-chain sign-in for truck ${code.truckId}. Tap this link before ${code.runsOutAt}: ${link}`;
  const share = () => { if (navigator.share) void navigator.share({ title: `Sign-in for truck ${code.truckId}`, text: message }).catch(() => {}); };
  return (
    <Notice tone="ok">
      <div className="stack-sm">
        <div>Sign-in code for truck <b>{code.truckId}</b>{code.driver !== "Not assigned" ? ` (${code.driver})` : ""}:</div>
        <div className="driver-code" aria-label="Driver's code">{code.code}</div>
        <div className="small">
          It works <b>once</b>, until <b>{code.runsOutAt}</b>. Easiest: send the driver the link, and one tap signs their phone in.
          Or read the code out; they open <b>{site}</b> and enter it.
          Drivers can also sign in with no code at all: they enter the truck number and ask, and you let them in from the top of any screen.
        </div>
        <div className="row-tight">
          <LinkButton small to={`https://wa.me/?text=${encodeURIComponent(message)}`}>Send on WhatsApp</LinkButton>
          {typeof navigator.share === "function" && <Button variant="secondary" small onClick={share}>Share…</Button>}
          <Button variant="secondary" small onClick={onClose}>Done</Button>
        </div>
      </div>
    </Notice>
  );
}
