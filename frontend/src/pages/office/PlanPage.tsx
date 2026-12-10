import { useState } from "react";
import { api } from "@/api";
import type { Plan, Route } from "@/api/types";
import { AsyncView, Button, CheckLine, Figure, Figures, FreshnessTag, LinkButton, Notice, PageHeader, Panel, RiskTag, StopNo, Tabs, Tag } from "@/components/ui";
import { SignatureLink } from "@/components/SignaturePad";
import { NoPlan } from "@/components/NoPlan";
import { StaleNotice } from "@/components/StaleNotice";
import { count, dayText, drops, isCollect, riskText, rupees, stopTitle } from "@/lib/format";
import { PricesPanel } from "@/components/PricesPanel";
import { useAsync } from "@/lib/useAsync";
import { ConditionsLine } from "./HomePage";

/** Orders a truck collects on the way: their collection and drop stay together on that truck. */
const collectedHere = (r: Route) => new Set(r.stops.filter(isCollect).map((s) => s.orderId));

/** Today's plan, or a draft for a later day that already has orders. */
export function PlanPage() {
  const days = useAsync(async () => {
    const orders = await api.getOrders();
    return [...new Set(orders.flatMap((o) => (!o.due && o.deliverOn ? [o.deliverOn] : [])))].sort();
  });
  const [day, setDay] = useState("today");
  const later = days.data ?? [];
  const shown = day === "today" || later.includes(day) ? day : "today";
  return (
    <>
      {later.length > 0 && (
        <div className="row-tight no-print">
          <span className="muted small">Day</span>
          <Tabs label="Day" value={shown} onChange={setDay} options={[{ value: "today", label: "Today" }, ...later.map((d) => ({ value: d, label: dayText(d) }))]} />
        </div>
      )}
      {shown === "today" ? <TodayPlan /> : <DraftPlan key={shown} day={shown} />}
    </>
  );
}

/** A draft plan for a later day, from the orders entered for it so far: to see in advance whether they fit the fleet. */
function DraftPlan({ day }: { day: string }) {
  const state = useAsync(() => api.previewPlan(day), [day]);
  const [truckId, setTruckId] = useState<string>();
  return (
    <AsyncView state={state}>{(plan) => {
      const stops = plan.routes.flatMap(drops);
      const route = plan.routes.find((r) => r.truckId === truckId) ?? plan.routes[0];
      const late = stops.filter((s) => s.late).length;
      const watch = stops.filter((s) => s.freshness === "Watch").length;
      return (
        <>
          <PageHeader title={`Draft plan for ${dayText(day)}`} subtitle={`${count(plan.routes.length, "truck")} would make ${count(stops.length, "delivery", "deliveries")}, from the orders entered so far.`}
            actions={<LinkButton to="/orders" variant="secondary">Change orders</LinkButton>} />
          <Notice>This is a draft, to check ahead of time that the orders fit your trucks. It is not saved and drivers do not see it. Every truck counts as available, and the usual traffic for each hour is used. The real plan is made on {dayText(day)} with that day's orders, trucks and traffic.</Notice>
          {plan.unplanned.length > 0 && <Notice tone="error"><b>Would not fit.</b> {plan.unplanned.join(" ")}</Notice>}
          {plan.stale.length > 0 && <Notice tone="warn"><b>Freshness already low on the day:</b> {plan.stale.map((g) => `${g.product} for ${g.shop} (${Math.round(g.freshness * 100)}% left)`).join(", ")}.</Notice>}
          <Figures>
            <Figure label="Deliveries" value={stops.length} note={late ? `${late} after the shop's delivery time` : "All on time"} />
            <Figure label="Arriving Good or OK" value={`${stops.length - watch} of ${stops.length}`} />
            <Figure label="Total distance" value={`${plan.totalKm} km`} />
            <CostFigure plan={plan} />
          </Figures>
          {route ? (
            <Panel title="Routes" flush>
              <Tabs label="Truck" value={route.truckId} onChange={setTruckId} options={plan.routes.map((r) => ({ value: r.truckId, label: r.truckId }))} />
              <p className="muted" style={{ padding: "10px 16px" }}>
                {route.truckType} truck, driver {route.driver}. {count(route.stops.length, "stop")}{route.base ? `, from ${route.base}` : ""}, {route.loadedCrates} of {route.capacity} crates, {route.km} km.
              </p>
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Stop</th><th>Shop</th><th>Arrives</th><th>Shop accepts</th><th>Freshness</th><th>Risk</th></tr></thead>
                  <tbody>
                    {route.stops.map((s) => (
                      <tr key={s.number}>
                        <td><StopNo n={s.number} /></td>
                        <td><div className="strong">{stopTitle(s)}</div><div className="muted small">{s.area}</div>{s.items.map((it) => <div key={it.name} className="muted small">{it.name}, {it.quantity} {it.unit}</div>)}</td>
                        <td className="nowrap"><div className="strong">{s.eta}</div>{s.late && <Tag tone="warn">Late</Tag>}</td>
                        <td className="nowrap">{isCollect(s) ? `Before ${s.windowUntil}` : `${s.windowFrom} to ${s.windowUntil}`}</td>
                        <td><FreshnessTag value={s.freshness} /></td>
                        <td className="nowrap"><div>{riskText(s.risk)}</div><RiskTag risky={s.risky} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          ) : <p className="empty">Nothing would be planned yet: no orders fit the trucks.</p>}
          <ConditionsLine plan={plan} draft />
        </>
      );
    }}</AsyncView>
  );
}

function TodayPlan() {
  const state = useAsync(() => api.getPlan());
  const [truckId, setTruckId] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function rebuild() {
    if (!window.confirm("Make a new plan? What happened so far is filed in the History and delivered goods are not planned again. Trucks already on the road keep their goods; the rest is planned from now.")) return;
    setBusy(true); setError("");
    try { await api.rebuildPlan(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
    await state.reload();
  }

  async function move(fromTruck: string, stopId: string, toTruck: string, toPosition: number) {
    setBusy(true); setError("");
    try { await api.moveStop({ fromTruck, stopId, toTruck, toPosition }); } catch (e) { setError((e as Error).message); }
    setBusy(false);
    await state.reload();
  }

  return (
    <AsyncView state={state}>{(plan) => {
      if (plan.routes.length === 0) return <NoPlan title="Plan" plan={plan} onChanged={() => void state.reload()} />;
      const route = plan.routes.find((r) => r.truckId === truckId) ?? plan.routes[0];
      const stops = plan.routes.flatMap(drops);  // deliveries; collections are steps towards them
      const watch = stops.filter((s) => s.freshness === "Watch").length;
      const risky = stops.filter((s) => s.risky).length;
      const late = stops.filter((s) => s.late).length;
      return (
        <>
          <PageHeader title="Plan" subtitle={`${count(plan.routes.length, "truck")} will make ${count(stops.length, "delivery", "deliveries")} on ${plan.date}.`}
            actions={<><LinkButton to="/orders" variant="secondary">Change orders</LinkButton><LinkButton to="/live">Open live map</LinkButton></>} />
          {error && <Notice tone="error">{error}</Notice>}
          {plan.outdated && (
            <Notice tone="warn">
              <div className="row-action">
                <div><b>Orders or trucks changed after the trucks left.</b> This plan does not include the changes yet.</div>
                <Button variant="secondary" disabled={busy} onClick={() => void rebuild()}>{busy ? "Planning…" : "Make a new plan"}</Button>
              </div>
            </Notice>
          )}
          {plan.unplanned.length > 0 && <Notice tone="error"><b>Not in today's plan.</b> {plan.unplanned.join(" ")}</Notice>}
          <StaleNotice plan={plan} onChanged={() => void state.reload()} />
          <Figures>
            <Figure label="Deliveries" value={stops.length} note={late ? `${late} after the shop's delivery time` : "All on time"} />
            <Figure label="Arriving Good or OK" value={`${stops.length - watch} of ${stops.length}`} note={watch ? `${watch} marked Watch, delivered early` : undefined} />
            <Figure label="Risky trips" value={risky} tone={risky ? "warn" : undefined} note={risky ? "Long on the road for how fast the goods spoil" : "None"} />
            <Figure label="Total distance" value={`${plan.totalKm} km`} />
            <CostFigure plan={plan} />
          </Figures>
          <div className="split">
            <Panel title="Routes" flush>
              <Tabs label="Truck" value={route.truckId} onChange={setTruckId} options={plan.routes.map((r) => ({ value: r.truckId, label: r.truckId }))} />
              {error && <div style={{ padding: "10px 16px 0" }}><Notice tone="error"><b>Not changed.</b> {error}</Notice></div>}
              {route.stops.some((s) => s.late) && <div style={{ padding: "10px 16px 0" }}><Notice tone="warn"><b>Warning:</b> {count(route.stops.filter((s) => s.late).length, "stop")} on this truck would arrive after the shop's delivery time.</Notice></div>}
              <p className="muted" style={{ padding: "10px 16px" }}>
                {route.truckType} truck, driver {route.driver}. {count(route.stops.length, "stop")}{route.base ? `, from ${route.base}` : ""}, {route.loadedCrates} of {route.capacity} crates loaded, {route.km} km.
              </p>
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Stop</th><th>Shop</th><th>Arrives</th><th>Shop accepts</th><th>Freshness</th><th>Risk</th><th>Change</th></tr></thead>
                  <tbody>
                    {route.stops.map((s) => (
                      <tr key={s.number}>
                        <td><StopNo n={s.number} /></td>
                        <td><div className="strong">{stopTitle(s)}</div><div className="muted small">{s.area}</div>{s.items.map((it) => <div key={it.name} className="muted small">{it.name}, {it.quantity} {it.unit}</div>)}</td>
                        <td className="nowrap"><div className="strong">{s.eta}</div>{s.late && <Tag tone="warn">Late</Tag>}</td>
                        <td className="nowrap">{isCollect(s) ? `Before ${s.windowUntil}` : `${s.windowFrom} to ${s.windowUntil}`}</td>
                        <td><FreshnessTag value={s.freshness} /></td>
                        <td className="nowrap"><div>{riskText(s.risk)}</div><RiskTag risky={s.risky} /></td>
                        <td className="nowrap">
                          {s.status === "done" ? <><span className="muted small">Delivered</span>{s.signed && <div><SignatureLink truckId={route.truckId} orderId={s.orderId} receivedBy={s.receivedBy} /></div>}</> : (
                            <div className="plan-edit">
                              <Button variant="secondary" disabled={busy || s.number === 1} aria-label="Earlier" onClick={() => void move(route.truckId, s.stopId, route.truckId, s.number - 1)}>↑</Button>
                              <Button variant="secondary" disabled={busy || s.number === route.stops.length} aria-label="Later" onClick={() => void move(route.truckId, s.stopId, route.truckId, s.number + 1)}>↓</Button>
                              {/* Only moves that can be made: the same kind of truck, and not goods this truck collects on the way. */}
                              {collectedHere(route).has(s.orderId)
                                ? <span className="muted small">Collected on the way: stays on {route.truckId}</span>
                                : <select className="input" disabled={busy || !plan.routes.some((r) => r.truckId !== route.truckId && r.truckType === route.truckType)} value="" aria-label="Move to truck" onChange={(e) => e.target.value && void move(route.truckId, s.stopId, e.target.value, 1000)}>
                                    <option value="">Move to…</option>
                                    {plan.routes.filter((r) => r.truckId !== route.truckId && r.truckType === route.truckType).map((r) => <option key={r.truckId} value={r.truckId}>{r.truckId}</option>)}
                                  </select>}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
            <div className="stack">
              <Panel title="Checked automatically"><div className="stack-sm">{plan.checks.map((c) => <CheckLine key={c}>{c}</CheckLine>)}</div></Panel>
              <Panel title="Freshness on arrival">
                <div className="stack-sm">
                  <div><b>Good.</b> At least 90% of its freshness left.</div>
                  <div><b>OK.</b> 80 to 90% left. Fine to sell.</div>
                  <div><b>Watch.</b> Under 80% left. Sell soon; any delay matters.</div>
                </div>
              </Panel>
              <Panel title="Risk">
                <p>Hours on the road × how fast the goods spoil: the share of freshness expected to be lost on the way. At 2% or more the trip is marked <b>Risky trip</b>, so check its cooling before it leaves.</p>
              </Panel>
            </div>
          </div>
          <PricesPanel onSaved={() => void state.reload()} />
          <ConditionsLine plan={plan} />
        </>
      );
    }}</AsyncView>
  );
}

/** The day's cost in ₹ when the office entered its prices; otherwise how much freshness is lost on the way. */
function CostFigure({ plan }: { plan: Plan }) {
  return plan.estimatedCost !== null && plan.estimatedCost !== undefined
    ? <Figure label="Estimated cost" value={rupees(plan.estimatedCost)} note="Running cost, lateness and lost freshness" />
    : <Figure label="Freshness lost" value={`${plan.freshnessLostPct}%`} note={plan.lateMinutes ? `of the goods' value · ${plan.lateMinutes} min late in all` : "of the goods' value, on the way"} />;
}
