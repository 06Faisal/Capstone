import { useState } from "react";
import { api } from "@/api";
import type { TruckType } from "@/api/types";
import { AsyncView, Badge, Button, Card, Field, LinkButton, Notice, PageHeader, Select, TextInput } from "@/components/ui";
import { useAsync } from "@/lib/useAsync";

export function TrucksPage() {
  const state = useAsync(async () => ({ trucks: await api.getTrucks(), meta: await api.getMeta() }));
  const [draft, setDraft] = useState({ id: "", type: "chilled" as TruckType, capacity: "", driver: "", spare: false });
  const [error, setError] = useState("");

  async function addTruck() {
    if (!draft.id.trim() || !(Number(draft.capacity) > 0)) return setError("Please enter the truck name and how much it holds.");
    try {
      await api.addTruck({ id: draft.id.trim(), type: draft.type, capacity: Number(draft.capacity), driver: draft.driver.trim() || "Not assigned", spare: draft.spare });
    } catch (e) {
      return setError((e as Error).message);
    }
    setDraft({ id: "", type: "chilled", capacity: "", driver: "", spare: false }); setError(""); await state.reload();
  }

  return (
    <AsyncView state={state}>{({ trucks, meta }) => {
      const label = (type: TruckType) => meta.truckTypes.find((t) => t.id === type)?.label ?? type;
      return (
      <>
        <PageHeader title="Step 2 · Check your trucks" subtitle="Switch off any truck that is not available today. The plan uses only the trucks that are on."
          actions={<LinkButton to="/plan">Next: see the plan</LinkButton>} />
        <div className="split">
          <div className="main stack">
            <div className="grid-auto">
              {trucks.map((t) => (
                <Card key={t.id} label={`Truck ${t.id}`}>
                  <div className="stack-sm">
                    <div className="row-between"><h2>{t.id}</h2><Badge tone={t.type === "frozen" ? "neutral" : "primary"}>{label(t.type)}</Badge></div>
                    <div>Holds {t.capacity} crates</div>
                    <div className="muted">Driver: {t.driver}</div>
                    <div className="muted">{t.role}</div>
                    <Button variant={t.availableToday ? "primary" : "secondary"} aria-pressed={t.availableToday} onClick={() => void api.setTruckAvailable(t.id, !t.availableToday).then(state.reload)}>
                      {t.availableToday ? "Available today (tap to switch off)" : "Not on a route today (tap to switch on)"}
                    </Button>
                    <Button variant="secondary" onClick={() => { if (window.confirm(`Remove truck ${t.id} for good?`)) void api.removeTruck(t.id).then(state.reload); }}>Remove truck</Button>
                  </div>
                </Card>
              ))}
            </div>
            <p className="muted">{trucks.filter((t) => t.availableToday && !t.spare).length} trucks will be used for today's plan; {trucks.filter((t) => t.availableToday && t.spare).length} spare kept at the depot for emergencies.</p>
          </div>
          <div className="side">
            <Card label="Add a truck">
              <div className="stack">
                <h2>Add a truck</h2>
                <Field label="Truck name or number">{(id) => <TextInput id={id} placeholder="e.g. C-06" value={draft.id} onChange={(e) => setDraft({ ...draft, id: e.target.value })} />}</Field>
                <Field label="Type">{(id) => <Select id={id} value={draft.type} onChange={(e) => setDraft({ ...draft, type: e.target.value as TruckType })}>{meta.truckTypes.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</Select>}</Field>
                <Field label="How many crates it holds">{(id) => <TextInput id={id} type="number" min={1} placeholder="e.g. 300" value={draft.capacity} onChange={(e) => setDraft({ ...draft, capacity: e.target.value })} />}</Field>
                <Field label="Driver's name">{(id) => <TextInput id={id} placeholder="optional" value={draft.driver} onChange={(e) => setDraft({ ...draft, driver: e.target.value })} />}</Field>
                <label className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
                  <input type="checkbox" checked={draft.spare} onChange={(e) => setDraft({ ...draft, spare: e.target.checked })} />
                  <span>Spare truck: stays at the depot, used only when another truck has a problem</span>
                </label>
                {error && <Notice error>{error}</Notice>}
                <Button onClick={() => void addTruck()}>Add truck</Button>
              </div>
            </Card>
          </div>
        </div>
      </>
      );
    }}</AsyncView>
  );
}
