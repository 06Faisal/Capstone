import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { DoorTimer } from "@/components/DoorTimer";
import { AsyncView, Button, Card, Notice, QuantityStepper } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { spokenTime } from "@/lib/format";
import { useDoorTimer } from "@/lib/useDoorTimer";
import { cargoChip, useMyRoute } from "./shared";

const UNLOADING_TARGET_MINUTES = 8;

/** What the unloading screen hands to the proof-of-delivery screen. */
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

  const action = timer.phase === "closed" ? <Button block large onClick={timer.open}>Doors opened: start unloading</Button>
    : timer.phase === "open" ? <Button block large variant="dark" onClick={timer.close}>Doors closed: unloading finished</Button>
    : <>
        <div className="strong" style={{ textAlign: "center" }}>Doors open {spokenTime(timer.seconds)} · {done} of {total} items fully out</div>
        <Button block large onClick={() => navigate(`/driver/proof/${stopNumber}`, { state: { doorSeconds: timer.seconds, counts } satisfies UnloadResult })}>Next: get it signed</Button>
      </>;

  return (
    <DriverScreen title={stop ? `${stop.shop}, ${stop.area}` : "Unloading"} subtitle={stop && route ? `Stop ${stop.number} of ${route.stops.length} · unloading` : undefined} cargo={route ? cargoChip(route) : undefined} action={stop && action}>
      <AsyncView state={state}>{() => !stop ? <Notice error>This stop is not on your route.</Notice> : (
        <>
          <DoorTimer timer={timer} />
          <Card flush label="Unload here">
            <div className="card__head"><h3>Unload here</h3><span className="muted small strong">{done} of {total} items done</span></div>
            {stop.items.map((it) => (
              <div key={it.name} className="card__row stack-sm">
                <div className="row-between"><span><b>{it.name}</b> <span className="muted small">· {it.whereInTruck}</span></span><b>{it.quantity} {it.unit}</b></div>
                <QuantityStepper value={counts[it.name] ?? 0} max={it.quantity} allLabel="All out" onChange={(v) => setCounts({ ...counts, [it.name]: v })} />
              </div>
            ))}
          </Card>
          <p className="muted small">Take out only this shop's items. If the shop cannot take something, lower its count and the office is told.</p>
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
