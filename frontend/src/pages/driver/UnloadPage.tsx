import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { DoorTimer } from "@/components/DoorTimer";
import { AsyncView, Button, LinkButton, Notice, Panel, QuantityStepper } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { spokenTime } from "@/lib/format";
import { useDoorTimer } from "@/lib/useDoorTimer";
import { cargoChip, useMyRoute, mustLoadFirst } from "./shared";

const UNLOADING_TARGET_MINUTES = 8;

/** What the unloading screen hands to the confirmation screen. */
export interface UnloadResult { doorSeconds: number; counts: Record<string, number>; }

export function UnloadPage() {
  const { stopNumber } = useParams();
  const state = useMyRoute();
  const timer = useDoorTimer(UNLOADING_TARGET_MINUTES);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const navigate = useNavigate();
  const route = state.data;
  const stop = route?.stops.find((s) => s.number === Number(stopNumber));
  const total = stop ? stop.items.length : 0;
  const done = stop ? stop.items.filter((it) => (counts[it.name] ?? 0) === it.quantity).length : 0;

  const action = route && mustLoadFirst(route) ? <LinkButton to="/driver/load" block large>Load the truck first</LinkButton>
    : stop && stop.status === "done" ? <LinkButton to="/driver" block large>Back to my stops</LinkButton>
    : timer.phase === "closed" ? <Button block large onClick={timer.open}>Doors opened: start unloading</Button>
    : timer.phase === "open" ? <Button block large onClick={timer.close}>Doors closed: unloading finished</Button>
    : <>
        <div className="strong" style={{ textAlign: "center" }}>Doors open {spokenTime(timer.seconds)}. {done} of {total} items fully out.</div>
        <Button block large onClick={() => navigate(`/driver/proof/${stop?.number ?? ""}`, { state: { doorSeconds: timer.seconds, counts } satisfies UnloadResult })}>Confirm the delivery</Button>
      </>;

  return (
    <DriverScreen title={stop ? stop.shop : "Unloading"} subtitle={stop && route ? `${stop.area}. Stop ${stop.number} of ${route.stops.length}` : undefined} cargo={route ? cargoChip(route) : undefined} action={stop && action}>
      <AsyncView state={state}>{() => !stop ? <Notice tone="error">This stop is not on your route.</Notice> : (
        <>
          <DoorTimer timer={timer} />
          <Panel title="Unload here" actions={<span className="muted small">{done} of {total} done</span>} flush>
            <div className="list">
              {stop.items.map((it) => (
                <div key={it.name} className="stack-sm">
                  <div className="row-between"><span><span className="strong">{it.name}</span><span className="muted small" style={{ display: "block" }}>{it.whereInTruck}</span></span><span className="strong">{it.quantity} {it.unit}</span></div>
                  <QuantityStepper value={counts[it.name] ?? 0} max={it.quantity} allLabel="All out" onChange={(v) => setCounts({ ...counts, [it.name]: v })} />
                </div>
              ))}
            </div>
          </Panel>
          <p className="muted small">Take out only this shop's items. If the shop cannot take something, lower its count and the office is told.</p>
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
