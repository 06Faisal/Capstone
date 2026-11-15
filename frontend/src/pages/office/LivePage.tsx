import { useState } from "react";
import { api } from "@/api";
import { MapView } from "@/components/MapView";
import { NoPlan } from "@/components/NoPlan";
import { AsyncView, Badge, Button, Card, LinkButton, PageHeader } from "@/components/ui";
import { doneStops, isWarm, itemsLine, temperature } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

export function LivePage() {
  const state = useAsync(() => api.getPlan());
  const [selectedId, setSelectedId] = useState<string>();
  const [expanded, setExpanded] = useState(false);
  return (
    <AsyncView state={state}>{(plan) => {
      if (plan.routes.length === 0) return <NoPlan title="On the road" plan={plan} />;
      const selected = plan.routes.find((r) => r.truckId === selectedId) ?? plan.routes.find((r) => r.status !== "On time") ?? plan.routes[0];
      return (
        <>
          <PageHeader title="On the road" subtitle="Tap a truck to see its route and remaining deliveries. Drag the map to move it and scroll to zoom."
            actions={<Button variant="secondary" onClick={() => setExpanded(!expanded)}>{expanded ? "Shrink map" : "Expand map"}</Button>} />
          <div className="split">
            <div className="main" style={expanded ? { flexBasis: "100%" } : undefined}>
              <MapView routes={plan.routes} depot={plan.depot} selectedId={selected.truckId} onSelect={setSelectedId} center={selected.position} zoom={12} height={expanded ? 760 : 560} />
            </div>
            <div className="side stack">
              <div className="stack-sm">
                {plan.routes.map((r) => (
                  <button key={r.truckId} type="button" className="choice" aria-pressed={r.truckId === selected.truckId} onClick={() => setSelectedId(r.truckId)}
                    style={{ textAlign: "left", background: r.truckId === selected.truckId ? "var(--surface)" : "var(--ice-50)", border: `2px solid ${r.truckId === selected.truckId ? r.color : "var(--ice-300)"}`, borderRadius: "var(--radius)", padding: "12px 14px", cursor: "pointer" }}>
                    <span className="row">
                      <span className="map-pill" style={{ background: r.color, transform: "none" }}>{r.truckId}</span>
                      <span className="grow"><span className="strong" style={{ display: "block" }}>{doneStops(r).length} of {r.stops.length} done</span><span className="muted small">Cargo {temperature(r.cargoTemp)} · {isWarm(r) ? "a little warm" : "normal"}</span></span>
                      <Badge tone={r.status === "On time" ? "ok" : "warn"}>{r.status}</Badge>
                    </span>
                  </button>
                ))}
              </div>
              <Card label="Selected truck">
                <h2>Truck {selected.truckId}</h2>
                <p className="muted">Driver {selected.driver} · {selected.truckType} truck · {selected.km} km route</p>
                {(selected.status === "Broken down" || selected.status === "Cooling failed") && <div style={{ marginTop: 10 }}><LinkButton to="/problems" variant="warn" block>See what you can do</LinkButton></div>}
                <div className="divided" style={{ marginTop: 8 }}>
                  {selected.stops.map((s) => (
                    <div key={s.number} className="row">
                      <span className={`stop-dot${s.status === "done" ? " stop-dot--done" : ""}`} style={s.status === "done" ? undefined : { borderColor: selected.color }}>{s.number}</span>
                      <span className="grow"><span className="strong" style={{ display: "block" }}>{s.shop}, {s.area}</span><span className="muted small">{itemsLine(s.items)}</span></span>
                      <span className="small strong" style={{ color: s.status === "waiting" ? "var(--warn)" : "var(--muted)", textAlign: "right" }}>
                        {s.status === "done" ? <>Done {s.deliveredAt}<br />doors {s.doorMinutes} min</> : s.status === "waiting" ? "Waiting" : `About ${s.eta}`}
                      </span>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          </div>
        </>
      );
    }}</AsyncView>
  );
}
