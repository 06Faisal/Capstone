import { useState } from "react";
import { api } from "@/api";
import { ThemeToggle } from "@/components/ThemeToggle";
import { AsyncView, Button, Field, Figure, Figures, LinkButton, Notice, Panel, Select, Tag, TextInput } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { setMyTruck, useMyTruck } from "@/lib/myTruck";
import { signOut, useWho } from "@/lib/session";
import { isWarm, onBoard, temperature } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import { useOutbox } from "@/lib/outbox";
import { readTemperature } from "@/lib/driverActions";
import { cargoChip, withPending, routeOf } from "./shared";

/** The driver reads the temperature off the truck's display and enters it here. */
function TemperatureEntry({ truck, setTemp, onSaved }: { truck: string; setTemp: number; onSaved: () => void }) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "warn" | "error"; text: string }>();
  async function save() {
    const tempC = Number(value);
    if (value.trim() === "" || !Number.isFinite(tempC)) { setMessage({ tone: "error", text: "Enter the temperature shown on the display, for example 3.5." }); return; }
    // A typing slip (30 for 3.0) would tell the office the cooling failed: check far-off readings once.
    if (Math.abs(tempC - setTemp) >= 10 && !window.confirm(`You entered ${tempC} °C, but this truck is set to ${setTemp} °C. Is ${tempC} °C right?`)) return;
    setBusy(true); setMessage(undefined);
    try {
      const outcome = await readTemperature(truck, tempC);
      setValue("");
      if (!outcome.sent) { setMessage({ tone: "warn", text: "No signal. The reading is saved on this phone and will be sent by itself. If the truck is too warm, call the office." }); setBusy(false); return; }
      const result = outcome.data;
      setMessage(result.tooWarm
        ? { tone: "warn", text: result.problem ? "Too warm. The office has been told and will call you. Keep the doors shut." : "Still too warm. The office already knows." }
        : { tone: "ok", text: "Saved. Temperature is normal." });
      onSaved();
    } catch (e) { setMessage({ tone: "error", text: (e as Error).message }); }
    setBusy(false);
  }
  return (
    <Panel title="Enter the temperature">
      <div className="stack-sm">
        <Field label="Temperature on the display (°C)">{(id) => <TextInput id={id} type="number" inputMode="decimal" step="0.1" placeholder="3.5" value={value} onChange={(e) => setValue(e.target.value)} />}</Field>
        <Button block disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save reading"}</Button>
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
      </div>
    </Panel>
  );
}

/** Which truck this phone belongs to: any truck with a route today. */
function TruckChooser({ truck }: { truck: string }) {
  const plan = useAsync(() => api.getPlan());
  const ids = plan.data?.routes.map((r) => r.truckId) ?? [];
  return (
    <Panel>
      <Field label="This phone is for truck" hint={plan.data && ids.length === 0 ? "No truck has a route today." : undefined}>{(id) => (
        <Select id={id} value={truck} onChange={(e) => setMyTruck(e.target.value)}>
          {!truck && <option value="">Choose…</option>}
          {(ids.includes(truck) || !truck ? ids : [truck, ...ids]).map((t) => <option key={t}>{t}</option>)}
        </Select>
      )}</Field>
    </Panel>
  );
}

export function TruckPage() {
  const truck = useMyTruck();
  const who = useWho();
  const loaded = useAsync(async () => { const route = await routeOf(truck); return { route, doors: await api.getDoorEvents(truck).catch(() => []) }; }, [truck]);
  const { jobs } = useOutbox();
  const state = { ...loaded, data: loaded.data && { ...loaded.data, route: withPending(loaded.data.route, jobs) } };
  const route = state.data?.route;
  return (
    <DriverScreen title={truck ? `Truck ${truck}` : "Your truck"} subtitle={route ? `${route.truckType} truck, ${onBoard(route)} on board` : undefined} cargo={route && cargoChip(route)}
      action={<LinkButton to="/driver/help" variant="secondary" block>Report a cooling problem</LinkButton>}>
      {who.role === "driver"
        ? <p className="muted small">This phone is signed in for truck <b>{truck}</b> only. If you drive another truck today, ask the office for its code.</p>
        : <TruckChooser truck={truck} />}
      {truck && <AsyncView state={state}>{({ route, doors }) => {
        const warm = isWarm(route);
        return (
          <>
            <Panel tone={warm ? "warn" : undefined}>
              <div className="muted">Cargo temperature</div>
              <div className="row-tight" style={{ alignItems: "baseline" }}><span className={`door__clock${warm ? " text-warn" : ""}`}>{temperature(route.cargoTemp)}</span><span className="muted">set to {route.setTemp} °C, at most {route.maxTemp} °C for these goods</span></div>
              <div className={`strong ${warm ? "text-warn" : "text-ok"}`} style={{ marginTop: 6 }}>{warm ? "A little warm. Keep the doors shut until the next stop." : "Normal"}</div>
            </Panel>
            <TemperatureEntry truck={truck} setTemp={route.setTemp} onSaved={() => void state.reload()} />
            <Figures>
              <Figure label="Cooling unit" value={route.status === "Cooling failed" ? "Not working" : "Working"} tone={route.status === "Cooling failed" ? "warn" : undefined} />
              <Figure label="Doors open today" value={`${doors.reduce((a, d) => a + d.minutes, 0)} min`} />
            </Figures>
            {route.readings.length > 0 && (
              <Panel title="Your readings today" flush>
                <div className="list">
                  {route.readings.slice(0, 5).map((r, i) => (
                    <div key={`${r.time}-${i}`} className="row-between"><span className="muted">{r.time}</span><span className="row-tight"><span className="strong">{temperature(r.tempC)}</span>{r.tooWarm && <Tag tone="warn">Too warm</Tag>}</span></div>
                  ))}
                </div>
              </Panel>
            )}
            <Panel title="Door openings today" flush>
              {doors.length === 0 ? <p className="empty">The doors have not been opened yet.</p> : (
                <div className="list">
                  {doors.map((d) => (
                    <div key={d.place + d.time} className="row-between"><span><span className="strong">{d.place}</span><span className="muted small" style={{ display: "block" }}>{d.time}. {d.detail}</span></span><span className="strong nowrap">{d.minutes} min</span></div>
                  ))}
                </div>
              )}
            </Panel>
          </>
        );
      }}</AsyncView>}
      <div className="row-between"><ThemeToggle /><button type="button" className="btn btn--ghost btn--small" onClick={() => void signOut()}>Sign out</button></div>
    </DriverScreen>
  );
}
