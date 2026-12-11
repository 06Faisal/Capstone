import { useNavigate, useParams } from "react-router-dom";
import { DoorTimer } from "@/components/DoorTimer";
import { AsyncView, Button, LinkButton, Notice, Panel, QuantityStepper } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { isCollect, spokenTime, stopTitle } from "@/lib/format";
import { useDoorTimer, useKept } from "@/lib/useDoorTimer";
import { cargoChip, useMyRoute, mustLoadFirst } from "./shared";
import { AllowedNote, NotHere, usePlace } from "./place";
import { useMyTruck } from "@/lib/myTruck";

const UNLOADING_TARGET_MINUTES = 8;

/** What the unloading screen hands to the confirmation screen. */
export interface UnloadResult { doorSeconds: number; counts: Record<string, number>; }

export function UnloadPage() {
  const { stopId } = useParams();
  const state = useMyRoute();
  const truck = useMyTruck();
  const timer = useDoorTimer(UNLOADING_TARGET_MINUTES, `${truck}:${stopId}`);
  const [counts, setCounts] = useKept<Record<string, number>>(`${truck}:${stopId}`, {});
  const navigate = useNavigate();
  const route = state.data;
  const stop = route?.stops.find((s) => s.stopId === stopId);
  const collecting = Boolean(stop && isCollect(stop));
  const left = stop ? stop.items.filter((it) => (counts[it.name] ?? 0) === 0) : [];
  const place = usePlace(route, stopId ?? "", stop?.position);

  function confirm() {
    if (!stop) return;
    // A line left at 0 means the shop took none of it. Ask, so a forgotten "All out" is not sent as "nothing delivered".
    if (left.length && !window.confirm(`${left.map((it) => it.name).join(", ")}: marked as none ${collecting ? "taken on board" : "delivered"}. Is that right?`)) return;
    navigate(`/driver/proof/${encodeURIComponent(stop.stopId)}`, { state: { doorSeconds: timer.seconds, counts } satisfies UnloadResult });
  }
  const total = stop ? stop.items.length : 0;
  const done = stop ? stop.items.filter((it) => (counts[it.name] ?? 0) === it.quantity).length : 0;

  const action = route && mustLoadFirst(route) ? <LinkButton to="/driver/load" block large>Load the truck first</LinkButton>
    : stop && stop.status === "done" ? <LinkButton to="/driver" block large>Back to my stops</LinkButton>
    : timer.phase === "closed" && stop && !place.ok ? <NotHere truck={truck} stopId={stop.stopId} name={stop.shop} place={place} reload={state.reload} />
    : timer.phase === "closed" ? <Button block large onClick={timer.open}>Doors opened: start {collecting ? "loading" : "unloading"}</Button>
    : timer.phase === "open" ? <Button block large onClick={timer.close}>Doors closed: {collecting ? "loading" : "unloading"} finished</Button>
    : <>
        <div className="strong" style={{ textAlign: "center" }}>Doors open {spokenTime(timer.seconds)}. {done} of {total} items fully {collecting ? "in" : "out"}.</div>
        <Button block large onClick={confirm}>{collecting ? "Confirm what was collected" : "Confirm the delivery"}</Button>
      </>;

  return (
    <DriverScreen title={stop ? stopTitle(stop) : "Unloading"} subtitle={stop && route ? `${stop.area}. Stop ${stop.number} of ${route.stops.length}` : undefined} cargo={route ? cargoChip(route) : undefined} action={stop && action}>
      <AsyncView state={state}>{() => !stop ? <Notice tone="error">This stop is not on your route.</Notice>
        : stop.status === "done" ? <Notice tone="ok"><b>{collecting ? "Collected" : "Delivered"}{stop.deliveredAt ? ` at ${stop.deliveredAt}` : ""}.</b> This stop is finished; nothing more to do here.</Notice> : (
        <>
          <AllowedNote place={place} />
          <DoorTimer timer={timer} effect={route?.doorEffect} />
          <Panel title={collecting ? "Take on board" : "Unload here"} actions={<span className="muted small">{done} of {total} done</span>} flush>
            <div className="list">
              {stop.items.map((it) => (
                <div key={it.name} className="stack-sm">
                  <div className="row-between"><span><span className="strong">{it.name}</span><span className="muted small" style={{ display: "block" }}>{it.whereInTruck}</span></span><span className="strong">{it.quantity} {it.unit}</span></div>
                  <QuantityStepper value={counts[it.name] ?? 0} max={it.quantity} allLabel={collecting ? "All in" : "All out"} disabled={timer.phase === "closed"} onChange={(v) => setCounts({ ...counts, [it.name]: v })} />
                </div>
              ))}
            </div>
          </Panel>
          <p className="muted small">{collecting
            ? "Count what you take on board for this shop. If less is handed over, lower its count and the office is told."
            : "Take out only this shop's items. If the shop cannot take something, lower its count and the office is told."}</p>
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
