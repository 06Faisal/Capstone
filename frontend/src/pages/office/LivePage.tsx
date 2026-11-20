import { useEffect, useState } from "react";
import { api } from "@/api";
import { MapView } from "@/components/MapView";
import { NoPlan } from "@/components/NoPlan";
import { SignatureLink } from "@/components/SignaturePad";
import { AsyncView, Button, LinkButton, PageHeader, Panel, RiskTag, StopNo, Tag } from "@/components/ui";
import { doneStops, isWarm, itemsLine, temperature } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

export function LivePage() {
  const state = useAsync(() => api.getPlan());
  const [selectedId, setSelectedId] = useState<string>();
  const [expanded, setExpanded] = useState(false);
  // The trucks move: fetch the positions again every half minute while this screen is open and visible.
  const { reload } = state;
  useEffect(() => {
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void reload(); }, 30_000);
    return () => window.clearInterval(timer);
  }, [reload]);

  return (
    <AsyncView state={state}>{(plan) => {
      if (plan.routes.length === 0) return <NoPlan title="Live map" plan={plan} />;
      const selected = plan.routes.find((r) => r.truckId === selectedId) ?? plan.routes.find((r) => r.status !== "On time") ?? plan.routes[0];
      const stuck = selected.status === "Broken down" || selected.status === "Cooling failed";
      return (
        <>
          <PageHeader title="Live map" subtitle="Select a truck to see its route and remaining deliveries. Positions refresh every 30 seconds."
            actions={<Button variant="secondary" onClick={() => setExpanded(!expanded)}>{expanded ? "Show truck list" : "Widen map"}</Button>} />
          <div className={expanded ? "stack" : "split split--wide-side"}>
            <MapView routes={plan.routes} depot={plan.depot} selectedId={selected.truckId} onSelect={setSelectedId} center={selected.position} zoom={12} height={expanded ? 720 : 620} />
            <div className="stack">
              <Panel title="Trucks" flush>
                <table className="table table--select">
                  <thead><tr><th>Truck</th><th>Done</th><th>Cargo</th><th>Position</th><th>Status</th></tr></thead>
                  <tbody>
                    {plan.routes.map((r) => (
                      <tr key={r.truckId} aria-selected={r.truckId === selected.truckId} onClick={() => setSelectedId(r.truckId)}>
                        <td>
                          <button type="button" className="row-tight strong nowrap" style={{ background: "none", border: 0, padding: 0, cursor: "pointer" }} onClick={() => setSelectedId(r.truckId)}>
                            <span className="dot" style={{ background: r.color }} />{r.truckId}
                          </button>
                        </td>
                        <td className="nowrap">{doneStops(r).length} of {r.stops.length}</td>
                        <td className={`nowrap${isWarm(r) ? " text-warn strong" : ""}`}>{temperature(r.cargoTemp)}</td>
                        <td className="nowrap small">{r.gps?.fresh ? <span title={`Accurate to about ${r.gps.accuracyM} m`}>GPS {r.gps.time}</span> : <span className="muted" title={r.gps ? `Last GPS at ${r.gps.time}` : "The driver app has not sent a position"}>Estimated</span>}</td>
                        <td><Tag tone={r.status === "On time" ? "ok" : "warn"}>{r.status}</Tag></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
              <Panel title={`Truck ${selected.truckId}`} actions={stuck ? <LinkButton to="/problems" small>See options</LinkButton> : undefined} flush>
                <p className="muted" style={{ padding: "10px 16px", borderBottom: "1px solid var(--border)" }}>Driver {selected.driver}. {selected.truckType} truck, {selected.km} km route.</p>
                <table className="table">
                  <tbody>
                    {selected.stops.map((s) => (
                      <tr key={s.number}>
                        <td style={{ width: 40 }}><StopNo n={s.number} done={s.status === "done"} /></td>
                        <td><div className="strong">{s.shop}</div><div className="muted small">{s.area}. {itemsLine(s.items)}</div><RiskTag risky={s.risky} /></td>
                        <td className="right small nowrap">
                          {s.status === "done" ? <><div>Done {s.deliveredAt}</div><div className="muted">doors {s.doorMinutes} min</div>{s.signed && <SignatureLink truckId={selected.truckId} orderId={s.orderId} receivedBy={s.receivedBy} />}</> : s.status === "waiting" ? <Tag tone="warn">Waiting</Tag> : <>About {s.eta}{s.late && <div><Tag tone="warn">Late</Tag></div>}</>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
              <Panel title="Temperature readings" flush>
                {selected.readings.length === 0 ? <p className="empty">The driver has not entered a reading yet.</p> : (
                  <table className="table">
                    <tbody>
                      {selected.readings.slice(0, 8).map((r, i) => (
                        <tr key={`${r.time}-${i}`}>
                          <td className="nowrap">{r.time}</td>
                          <td className={`right nowrap${r.tooWarm ? " text-warn strong" : ""}`}>{temperature(r.tempC)}</td>
                          <td className="right">{r.tooWarm ? <Tag tone="warn">Too warm</Tag> : <Tag tone="ok">OK</Tag>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Panel>
            </div>
          </div>
        </>
      );
    }}</AsyncView>
  );
}
