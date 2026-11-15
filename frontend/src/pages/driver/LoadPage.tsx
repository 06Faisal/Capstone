import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api";
import { useAsync } from "@/lib/useAsync";
import { DoorTimer } from "@/components/DoorTimer";
import { AsyncView, Button, Card } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { quantityLabel, spokenTime } from "@/lib/format";
import { useDoorTimer } from "@/lib/useDoorTimer";
import { cargoChip, useMyRoute } from "./shared";

const LOADING_TARGET_MINUTES = 20;

export function LoadPage() {
  const truck = useMyTruck();
  const state = useMyRoute();
  const meta = useAsync(() => api.getMeta());
  const timer = useDoorTimer(LOADING_TARGET_MINUTES);
  const [loaded, setLoaded] = useState<Record<number, boolean>>({});
  const navigate = useNavigate();
  const route = state.data;
  const total = route ? route.stops.length : 0;
  const done = route ? route.stops.filter((s) => loaded[s.number]).length : 0;

  const action = timer.phase === "closed" ? <Button block large onClick={timer.open}>Doors opened: start loading</Button>
    : timer.phase === "open" ? <Button block large variant="dark" onClick={timer.close}>Doors closed: loading finished</Button>
    : <>
        <div className="strong" style={{ textAlign: "center" }}>Doors open {spokenTime(timer.seconds)} · {done} of {total} stops loaded</div>
        <Button block large onClick={() => void api.recordLoading(truck, timer.seconds, done).then(() => navigate("/driver"))}>Start my route</Button>
      </>;

  return (
    <DriverScreen title="Load the truck" subtitle={meta.data?.depotName} cargo={route ? cargoChip(route) : undefined} action={action}>
      <AsyncView state={state}>{(route) => (
        <>
          <DoorTimer timer={timer} />
          <Card flush label="Loading list">
            <div className="card__head"><h3>Load in this order</h3><span className="muted small strong">{done} of {total} stops</span></div>
            {[...route.stops].reverse().map((s) => (
              <div key={s.number} className="card__row row" style={{ flexWrap: "nowrap" }}>
                <span className="grow">
                  <b>{s.number} · {s.shop}</b>
                  {s.items.map((it) => <span key={it.name} className="muted small" style={{ display: "block" }}>{it.name} · {it.quantity} {it.unit} · {it.whereInTruck}</span>)}
                </span>
                <button type="button" className="stepper__all" style={{ flex: "0 0 96px" }} aria-pressed={Boolean(loaded[s.number])} onClick={() => setLoaded({ ...loaded, [s.number]: !loaded[s.number] })}>
                  {loaded[s.number] ? "Loaded" : `Load ${quantityLabel(s.items)}`}
                </button>
              </div>
            ))}
          </Card>
          <p className="muted small">Last stop goes in first. Tap a button when that stop's goods are all in.</p>
        </>
      )}</AsyncView>
    </DriverScreen>
  );
}
