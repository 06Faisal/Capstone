import { useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { deliver } from "@/lib/driverActions";
import { AsyncView, Button, Checkbox, Field, LinkButton, Notice, Panel, TextInput } from "@/components/ui";
import { forgetStop } from "@/lib/useDoorTimer";
import { SignaturePad } from "@/components/SignaturePad";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { isCollect, spokenTime } from "@/lib/format";
import { cargoChip, useMyRoute } from "./shared";
import type { UnloadResult } from "./UnloadPage";

export function ProofPage() {
  const { stopId = "" } = useParams();
  // The counts come from the unloading screen. Without them (the page was reloaded) they are counted again there,
  // never sent as "nothing delivered".
  const result = useLocation().state as UnloadResult | null;
  const truck = useMyTruck();
  const state = useMyRoute();
  const navigate = useNavigate();
  const [receivedBy, setReceivedBy] = useState("");
  const [damaged, setDamaged] = useState(false);
  const [signature, setSignature] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);  // a second tap before the screen updates does nothing
  const route = state.data;
  const stop = route?.stops.find((s) => s.stopId === stopId);
  const collecting = Boolean(stop && isCollect(stop));
  if (!result) return <Navigate to={`/driver/unload/${encodeURIComponent(stopId)}`} replace />;

  async function send() {
    if (!stop || !result) return;
    if (!receivedBy.trim()) return setError(collecting ? "Enter the name of the person who handed the goods over." : "Enter the name of the person who received the goods.");
    if (!signature) return setError(collecting ? "Ask them to sign in the box." : "Ask the receiver to sign in the box.");
    if (sending.current || stop.status === "done") return;
    sending.current = true;
    setBusy(true);
    try {
      await deliver({ truckId: truck, stopId: stop.stopId, doorSeconds: result.doorSeconds, receivedBy: receivedBy.trim(), damaged, signature,
        delivered: stop.items.map((it) => ({ name: it.name, delivered: result.counts[it.name] ?? 0, expected: it.quantity, unit: it.unit })) }, collecting ? `Collection for ${stop.shop}` : `Delivery to ${stop.shop}`);
      forgetStop(`${truck}:${stop.stopId}`);
      navigate("/driver", { replace: true });
    } catch (e) {
      setError((e as Error).message); setBusy(false); sending.current = false;
    }
  }

  return (
    <DriverScreen title={collecting ? "Confirm the collection" : "Confirm the delivery"} subtitle={stop && route ? `${stop.shop}, ${stop.area}. Stop ${stop.number} of ${route.stops.length}` : undefined} cargo={route ? cargoChip(route) : undefined}
      action={stop && (stop.status === "done" ? <LinkButton to="/driver" block large>Back to my stops</LinkButton>
        : <Button block large disabled={busy} onClick={() => void send()}>{busy ? "Sending…" : "Send and continue"}</Button>)}>
      <AsyncView state={state}>{() => !stop ? <Notice tone="error">This stop is not on your route.</Notice>
        : stop.status === "done" ? <Notice tone="ok"><b>Already sent{stop.deliveredAt ? ` at ${stop.deliveredAt}` : ""}.</b> This stop is finished.</Notice> : (
        <>
          <Panel title={collecting ? "Taken on board" : "Delivered"} flush>
            <div className="list">
              {stop.items.map((it) => <div key={it.name} className="row-between"><span>{it.name}</span><span className="strong">{result.counts[it.name] ?? 0} of {it.quantity} {it.unit}</span></div>)}
              <div className="row-between"><span>Doors open</span><span className="strong">{spokenTime(result.doorSeconds)}</span></div>
            </div>
          </Panel>
          <Field label={collecting ? "Handed over by" : "Received by"} hint={collecting ? "Name of the person who gave you the goods." : "Name of the person at the shop."}>{(id) => <TextInput id={id} maxLength={80} autoComplete="off" value={receivedBy} onChange={(e) => { setReceivedBy(e.target.value); setError(""); }} />}</Field>
          <div className="field"><span className="field__label">{collecting ? "Their signature" : "Receiver's signature"}</span><SignaturePad onChange={(png) => { setSignature(png); setError(""); }} /></div>
          <Checkbox checked={damaged} onChange={setDamaged}>{collecting ? "Some goods were damaged or missing" : "The shop reported damaged or missing goods"}</Checkbox>
          {error && <Notice tone="error">{error}</Notice>}
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
