import { useState } from "react";
import { api } from "@/api";
import { AsyncView, Button, Card, CheckLine, FreshnessBadge, LinkButton, Notice, PageHeader, Segmented, Stat } from "@/components/ui";
import { NoPlan } from "@/components/NoPlan";
import { count, rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

export function PlanPage() {
  const state = useAsync(() => api.getPlan());
  const [truckId, setTruckId] = useState<string>();
  return (
    <AsyncView state={state}>{(plan) => {
      if (plan.routes.length === 0) return <NoPlan title="Step 3 · Today's plan" plan={plan} />;
      const route = plan.routes.find((r) => r.truckId === truckId) ?? plan.routes[0];
      const stops = plan.routes.flatMap((r) => r.stops);
      const watch = stops.filter((s) => s.freshness === "Watch").length;
      return (
        <>
          <PageHeader title="Step 3 · Today's plan" subtitle={`${count(plan.routes.length, "truck")} will make ${count(stops.length, "delivery", "deliveries")}. Check it, then send it to the drivers.`}
            actions={<><LinkButton to="/orders" variant="secondary">Change something</LinkButton><LinkButton to="/live">Send plan to drivers</LinkButton></>} />
          {plan.outdated && (
            <Notice error>
              <b>Orders or trucks changed after the trucks left.</b> This plan does not include the changes yet. Making a new plan starts the day again from the dispatch time,
              and clears today's recorded deliveries and problems.{" "}
              <Button variant="secondary" onClick={() => void api.rebuildPlan().then(state.reload)}>Make a new plan</Button>
            </Notice>
          )}
          <div className="grid-auto">
            <Stat label="Deliveries" value={stops.length} />
            <Stat label="Freshness on arrival" value={`Good or OK for ${stops.length - watch}`} tone="ok" note={watch ? `${watch} marked Watch, delivered early` : undefined} />
            <Stat label="Total distance" value={`${plan.totalKm} km`} />
            <Stat label="Estimated cost" value={rupees(plan.estimatedCost)} note="fuel and running + freshness" />
          </div>
          <div className="split">
            <div className="main">
              <Card label="Truck routes">
                <div className="stack">
                  <h2>Pick a truck to see its stops</h2>
                  <Segmented label="Truck" value={route.truckId} onChange={setTruckId} options={plan.routes.map((r) => ({ value: r.truckId, label: r.truckId }))} />
                  <div className="muted"><b style={{ color: "var(--ink)" }}>Truck {route.truckId} · {route.truckType}</b> · Driver {route.driver} · {count(route.stops.length, "stop")} · {route.loadedCrates} of {route.capacity} loaded · {route.km} km</div>
                  <div className="divided">
                    {route.stops.map((s) => (
                      <div key={s.number} className="row">
                        <span className="stop-dot">{s.number}</span>
                        <div style={{ flex: "1 1 220px" }}>
                          <div className="strong">{s.shop}, {s.area}</div>
                          {s.items.map((it) => <div key={it.name} className="muted small">{it.name} · {it.quantity} {it.unit}</div>)}
                        </div>
                        <div style={{ flex: "0 1 190px" }}><div>Arrives <b>{s.eta}</b></div><div className="muted small">Shop accepts {s.windowFrom} to {s.windowUntil}</div></div>
                        <FreshnessBadge value={s.freshness} />
                      </div>
                    ))}
                  </div>
                </div>
              </Card>
            </div>
            <div className="side stack">
              {plan.unplanned.length > 0 && <Notice error><b>Not in today's plan:</b> {plan.unplanned.join(" ")}</Notice>}
              <Card label="Checks"><div className="stack-sm"><h2>The app checked these for you</h2>{plan.checks.map((c) => <CheckLine key={c}>{c}</CheckLine>)}</div></Card>
              <Card label="Freshness labels">
                <div className="stack-sm">
                  <h2>What the freshness labels mean</h2>
                  <div><b style={{ color: "var(--ok)" }}>Good</b>: at least 90% of its freshness left on arrival.</div>
                  <div><b>OK</b>: 80 to 90% left. Fine to sell.</div>
                  <div><b style={{ color: "var(--warn)" }}>Watch</b>: under 80% left. Sell soon; any delay matters.</div>
                </div>
              </Card>
            </div>
          </div>
        </>
      );
    }}</AsyncView>
  );
}
