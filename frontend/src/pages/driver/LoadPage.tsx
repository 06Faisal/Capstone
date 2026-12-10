import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api";
import { useAsync } from "@/lib/useAsync";
import { DoorTimer } from "@/components/DoorTimer";
import { AsyncView, Button, LinkButton, Notice, Panel } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { quantityLabel, spokenTime } from "@/lib/format";
import { useDoorTimer } from "@/lib/useDoorTimer";
import { loadTruck } from "@/lib/driverActions";
import { cargoChip, loadedAtDepot, mustLoadFirst, useMyRoute } from "./shared";
import { AllowedNote, LOADING, NotHere, usePlace } from "./place";

const LOADING_TARGET_MINUTES = 20;

export function LoadPage() {
  const truck = useMyTruck();
  const state = useMyRoute();
  const meta = useAsync(() => api.getMeta());
  const timer = useDoorTimer(LOADING_TARGET_MINUTES);
  const [loaded, setLoaded] = useState<Record<number, boolean>>({});
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const route = state.data;
  const toLoad = route ? loadedAtDepot(route) : [];
  const total = toLoad.length;
  const done = toLoad.filter((s) => loaded[s.number]).length;
  const place = usePlace(route, LOADING, route?.loadPosition);

  async function start() {
    if (done < total && !window.confirm(`Only ${done} of ${total} stops are marked as loaded. Start the route anyway?`)) return;
    try { await loadTruck(truck, timer.seconds, done); navigate("/driver"); } catch (e) { setError((e as Error).message); }
  }

  const finished = route && !mustLoadFirst(route);
  const depot = route?.base ?? meta.data?.depotName ?? "the depot";
  const action = finished ? <LinkButton to="/driver" block large>Go to my stops</LinkButton>
    : timer.phase === "closed" && route && !place.ok ? <NotHere truck={truck} stopId={LOADING} name={depot} place={place} reload={state.reload} />
    : timer.phase === "closed" ? <Button block large onClick={timer.open}>Doors opened: start loading</Button>
    : timer.phase === "open" ? <Button block large onClick={timer.close}>Doors closed: loading finished</Button>
    : <>
        <div className="strong" style={{ textAlign: "center" }}>Doors open {spokenTime(timer.seconds)}. {done} of {total} stops loaded.</div>
        <Button block large onClick={() => void start()}>Start my route</Button>
      </>;

  return (
    <DriverScreen title="Load the truck" subtitle={route?.base ?? meta.data?.depotName} cargo={route ? cargoChip(route) : undefined} action={action}>
      <AsyncView state={state}>{(route) => (
        <>
          {error && <Notice tone="error">{error}</Notice>}
          {!finished && <AllowedNote place={place} />}
          {finished ? <Notice tone="ok"><b>{route.loadedAt ? `Loaded at ${route.loadedAt}.` : "This truck takes its cargo over on the road."}</b> The list below shows where each stop's goods are.</Notice>
            : <DoorTimer timer={timer} />}
          <Panel title="Load in this order" actions={<span className="muted small">{done} of {total} stops</span>} flush>
            <div className="list">
              {[...loadedAtDepot(route)].reverse().map((s) => (
                <div key={s.number} className="row-tight" style={{ alignItems: "flex-start" }}>
                  <span className="grow">
                    <span className="strong">{s.number}. {s.shop}</span>
                    {s.items.map((it) => <span key={it.name} className="muted small" style={{ display: "block" }}>{it.name}, {it.quantity} {it.unit}. {it.whereInTruck}</span>)}
                  </span>
                  {!finished && (
                    <button type="button" className="toggle toggle--compact" aria-pressed={Boolean(loaded[s.number])} aria-label={`${s.shop}: ${loaded[s.number] ? "loaded" : `load ${quantityLabel(s.items)}`}`} onClick={() => setLoaded({ ...loaded, [s.number]: !loaded[s.number] })}>
                      {loaded[s.number] ? "Loaded" : "Load"}
                    </button>
                  )}
                </div>
              ))}
            </div>
          </Panel>
          <p className="muted small">The last stop goes in first. Mark a stop when all its goods are in.</p>
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
