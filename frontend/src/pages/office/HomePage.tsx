import { Link } from "react-router-dom";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { CountUp, ProgressBar } from "@/components/CountUp";
import { MapView } from "@/components/MapView";
import { NoPlan } from "@/components/NoPlan";
import { AsyncView, Badge, Card, LinkButton, PageHeader, Stat } from "@/components/ui";
import { doneStops, itemsLine, nextStop, rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

const STEPS = [
  { title: "Orders added", to: "/orders", action: "View" },
  { title: "Trucks checked", to: "/trucks", action: "View" },
  { title: "Plan made", to: "/plan", action: "View" },
  { title: "Trucks on the road", to: "/live", action: "Open" },
  { title: "End-of-day report", to: "/summary", action: "Preview" },
];

export function HomePage() {
  const state = useAsync(async () => ({ plan: await api.getPlan(), problems: await api.getProblems(), orders: await api.getOrders(), trucks: await api.getTrucks() }));
  return (
    <AsyncView state={state}>{({ plan, problems, orders, trucks }) => {
      if (plan.routes.length === 0) return <NoPlan title="Welcome" plan={plan} orders={orders.length} trucks={trucks.length} />;
      const all = plan.routes.flatMap((r) => r.stops);
      const done = all.filter((s) => s.status === "done").length;
      const waiting = all.filter((s) => s.status === "waiting").length;
      const open = problems.filter((p) => !p.chosenOptionId);
      // How far the day has got: each step counts as done once its data exists.
      const current = [orders.length > 0, trucks.length > 0, plan.routes.length > 0, done > 0, false].indexOf(false);
      const upcoming = plan.routes.flatMap((r) => { const s = nextStop(r); return s ? [{ r, s }] : []; }).sort((a, b) => a.s.eta.localeCompare(b.s.eta));
      return (
        <>
          <PageHeader title={`${done} of ${all.length} deliveries done.${open.length ? ` ${open.length === 1 ? "One truck needs" : `${open.length} trucks need`} you.` : ""}`}
            subtitle={`${plan.date} · ${plan.depotName}`}
            actions={<><LinkButton to="/orders" variant="secondary">Add an order</LinkButton><LinkButton to="/live">Open live map</LinkButton></>} />
          {open.map((p) => (
            <Card key={p.id} tone="warn" label="Needs you now">
              <div className="row">
                <span className="attention"><Icon name="alert" size={28} /></span>
                <div className="grow"><h2>{p.title}</h2><p>{p.summary}</p></div>
                <LinkButton to="/problems" variant="warn">Compare the {p.options.length} choices</LinkButton>
              </div>
            </Card>
          ))}
          <div className="split">
            <div className="side stack">
              <Card label="Today so far">
                <div className="stack">
                  <h2>Today so far</h2>
                  <div><span className="big-number"><CountUp value={done} /></span> <span className="muted">of {all.length} deliveries done</span>
                    <div style={{ marginTop: 10 }}><ProgressBar value={done} max={all.length} label={`${done} of ${all.length} done`} /></div>
                  </div>
                  <div className="grid-2">
                    <Stat label="On time so far" value={`${done} of ${done}`} tone="ok" />
                    <Stat label="Waiting on a problem" value={waiting} tone={waiting ? "warn" : undefined} />
                    <Stat label="Total distance" value={`${plan.totalKm} km`} />
                    <Stat label="Estimated cost" value={rupees(plan.estimatedCost)} />
                  </div>
                </div>
              </Card>
            </div>
            <div className="main">
              <Card label="Where the trucks are">
                <div className="stack-sm">
                  <div className="row-between"><h2>Where the trucks are</h2><Link to="/live" className="strong">Open full map</Link></div>
                  <MapView routes={plan.routes} depot={plan.depot} center={plan.depot} zoom={11} height={360} />
                </div>
              </Card>
            </div>
          </div>
          <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", alignItems: "start" }}>
            <Card label="Your day">
              <h2>Your day, step by step</h2>
              <div className="divided" style={{ marginTop: 8 }}>
                {STEPS.map((s, i) => (
                  <div key={s.to} className="row">
                    <span className={`stop-dot${i < current ? " stop-dot--done" : ""}`}>{i < current ? <Icon name="check" size={16} /> : i + 1}</span>
                    <span className="grow strong">{s.title}</span>
                    <LinkButton to={s.to} variant={i === current ? "primary" : "secondary"}>{s.action}</LinkButton>
                  </div>
                ))}
              </div>
            </Card>
            <Card label="Trucks">
              <h2>Trucks</h2>
              <div className="divided" style={{ marginTop: 8 }}>
                {plan.routes.map((r) => (
                  <div key={r.truckId} className="row">
                    <span style={{ width: 12, height: 12, borderRadius: "50%", background: r.color }} /><span className="strong">{r.truckId}</span>
                    <span className="grow muted">{doneStops(r).length} of {r.stops.length} done</span>
                    <Badge tone={r.status === "On time" ? "ok" : "warn"}>{r.status}</Badge>
                  </div>
                ))}
              </div>
            </Card>
            <Card label="Next deliveries">
              <h2>Next deliveries</h2>
              <div className="divided" style={{ marginTop: 8 }}>
                {upcoming.map(({ r, s }) => (
                  <div key={r.truckId}>
                    <div className="strong" style={s.status === "waiting" ? { color: "var(--warn)" } : undefined}>{s.status === "waiting" ? "Waiting" : s.eta} · {s.shop}, {s.area}</div>
                    <div className="muted small">{r.truckId} · {itemsLine(s.items)}</div>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </>
      );
    }}</AsyncView>
  );
}
