import { useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { AsyncView, Button, Card, Field, Notice, TextInput } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { spokenTime } from "@/lib/format";
import { cargoChip, useMyRoute } from "./shared";
import type { UnloadResult } from "./UnloadPage";

export function ProofPage() {
  const { stopNumber } = useParams();
  const result = (useLocation().state ?? { doorSeconds: 0, counts: {} }) as UnloadResult;
  const truck = useMyTruck();
  const state = useMyRoute();
  const navigate = useNavigate();
  const [receivedBy, setReceivedBy] = useState("");
  const [damaged, setDamaged] = useState(false);
  const [error, setError] = useState("");
  const route = state.data;
  const stop = route?.stops.find((s) => s.number === Number(stopNumber));

  async function send() {
    if (!stop) return;
    if (!receivedBy.trim()) return setError("Please enter the name of the person who received the goods.");
    await api.recordDelivery({ truckId: truck, stopNumber: stop.number, doorSeconds: result.doorSeconds, receivedBy: receivedBy.trim(), damaged,
      delivered: stop.items.map((it) => ({ name: it.name, delivered: result.counts[it.name] ?? 0, expected: it.quantity, unit: it.unit })) });
    navigate("/driver");
  }

  return (
    <DriverScreen title="Delivery done" subtitle={stop && route ? `${stop.shop}, ${stop.area} · stop ${stop.number} of ${route.stops.length}` : undefined} cargo={route ? cargoChip(route) : undefined}
      action={stop && <Button block large onClick={() => void send()}>Send and continue</Button>}>
      <AsyncView state={state}>{() => !stop ? <Notice error>This stop is not on your route.</Notice> : (
        <>
          <Card label="What was delivered">
            <div className="stack-sm">
              {stop.items.map((it) => <div key={it.name} className="row-between"><span>{it.name}</span><b>{result.counts[it.name] ?? 0} of {it.quantity} {it.unit}</b></div>)}
              <div style={{ height: 1, background: "var(--hairline)" }} />
              <div className="row-between"><span>Doors open</span><b>{spokenTime(result.doorSeconds)}</b></div>
            </div>
          </Card>
          <Field label="Received by">{(id) => <TextInput id={id} placeholder="Name of the person at the shop" value={receivedBy} onChange={(e) => { setReceivedBy(e.target.value); setError(""); }} />}</Field>
          <Field label="Photo of the goods" hint="Opens the phone camera.">{(id) => <input id={id} className="input" type="file" accept="image/*" capture="environment" />}</Field>
          <label className="row"><input type="checkbox" style={{ width: 22, height: 22 }} checked={damaged} onChange={(e) => setDamaged(e.target.checked)} /><span>Shop reported damaged or missing goods</span></label>
          {error && <Notice error>{error}</Notice>}
          <p className="muted small row"><Icon name="camera" size={16} />A signature pad will be added here in the next version.</p>
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
