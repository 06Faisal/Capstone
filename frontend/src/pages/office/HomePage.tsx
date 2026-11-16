import { Link } from "react-router-dom";
import { api } from "@/api";
import type { Plan } from "@/api/types";
import { MapView } from "@/components/MapView";
import { NoPlan } from "@/components/NoPlan";
import { AsyncView, Figure, Figures, LinkButton, Notice, PageHeader, Panel, Tag } from "@/components/ui";
import { doneStops, itemsLine, nextStop, rupees, temperature } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

/** One line saying what today's travel times and temperatures are based on. */
export function ConditionsLine({ plan }: { plan: Plan }) {
  const c = plan.conditions;
  return (
    <p className="muted small">
      Outside now {temperature(c.outsideNowC)}, high {temperature(c.outsideHighC)} ({c.weather === "forecast" ? "today's forecast" : "typical for this month; the forecast could not be reached"}).
      {" "}Travel times use {c.traffic === "live" ? "Google traffic measured today" : "the usual traffic for the time of day"}.
    </p>
  );
}

export function HomePage() {
  const state = useAsync(async () => {
    const [plan, problems, orders, trucks] = await Promise.all([api.getPlan(), api.getProblems(), api.getOrders(), api.getTrucks()]);
    return { plan, problems, orders, trucks };
  });
  return (
    <AsyncView state={state}>{({ plan, problems, orders, trucks }) => {
      if (plan.routes.length === 0) return <NoPlan title="Overview" plan={plan} orders={orders.length} trucks={trucks.length} />;
      const all = plan.routes.flatMap((r) => r.stops);
      const done = all.filter((s) => s.status === "done").length;
      const waiting = all.filter((s) => s.status === "waiting").length;
      const open = problems.filter((p) => p.options.length > 0 && !p.chosenOptionId);
      const upcoming = plan.routes.flatMap((r) => { const s = nextStop(r); return s ? [{ r, s }] : []; }).sort((a, b) => a.s.eta.localeCompare(b.s.eta));
      return (
        <>
          <PageHeader title="Overview" subtitle={`${plan.date}, ${plan.depotName}`}
            actions={<><LinkButton to="/orders" variant="secondary">Add an order</LinkButton><LinkButton to="/live">Open live map</LinkButton></>} />
          {open.map((p) => (
            <Notice key={p.id} tone="warn">
              <div className="row-between">
                <div><div className="strong">{p.title}</div><div>{p.summary}</div></div>
                <LinkButton to="/problems">Compare {p.options.length} options</LinkButton>
              </div>
            </Notice>
          ))}
          <Figures>
            <Figure label="Deliveries done" value={`${done} of ${all.length}`} />
            <Figure label="Waiting on a problem" value={waiting} tone={waiting ? "warn" : undefined} />
            <Figure label="Trucks out" value={plan.routes.length} />
            <Figure label="Total distance" value={`${plan.totalKm} km`} />
            <Figure label="Estimated cost" value={rupees(plan.estimatedCost)} />
          </Figures>
          <div className="split split--wide-side">
            <Panel title="Where the trucks are" actions={<Link to="/live">Full map</Link>} flush>
              <MapView routes={plan.routes} depot={plan.depot} center={plan.depot} zoom={11} height={420} flat />
            </Panel>
            <div className="stack">
              <Panel title="Trucks" flush>
                <table className="table">
                  <thead><tr><th>Truck</th><th>Done</th><th>Status</th></tr></thead>
                  <tbody>
                    {plan.routes.map((r) => (
                      <tr key={r.truckId}>
                        <td><span className="row-tight"><span className="dot" style={{ background: r.color }} /><span className="strong">{r.truckId}</span></span></td>
                        <td>{doneStops(r).length} of {r.stops.length}</td>
                        <td><Tag tone={r.status === "On time" ? "ok" : "warn"}>{r.status}</Tag></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
              <Panel title="Next deliveries" flush>
                {upcoming.length === 0 ? <p className="empty">Every delivery is done.</p> : (
                  <table className="table">
                    <thead><tr><th>Due</th><th>Shop</th><th>Truck</th></tr></thead>
                    <tbody>
                      {upcoming.map(({ r, s }) => (
                        <tr key={r.truckId}>
                          <td className="nowrap">{s.status === "waiting" ? <Tag tone="warn">Waiting</Tag> : s.eta}</td>
                          <td><div className="strong">{s.shop}</div><div className="muted small">{s.area}. {itemsLine(s.items)}</div></td>
                          <td className="nowrap">{r.truckId}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Panel>
            </div>
          </div>
          <ConditionsLine plan={plan} />
        </>
      );
    }}</AsyncView>
  );
}
