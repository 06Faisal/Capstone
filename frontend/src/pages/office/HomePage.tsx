import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api";
import type { Plan, Problem, Route, Stop } from "@/api/types";
import { Icon } from "@/components/Icon";
import { NoPlan } from "@/components/NoPlan";
import { StaleNotice } from "@/components/StaleNotice";
import { SignatureLink } from "@/components/SignaturePad";
import { AsyncView, LinkButton, Notice } from "@/components/ui";
import { dayMinutes, drops, isCollect, itemsLine, riskText, rupees, stopTitle, temperature } from "@/lib/format";
import { useAsync, useRefresh } from "@/lib/useAsync";
import "./HomePage.css";

/** One line saying what today's travel times and temperatures are based on. */
/** What the plan's figures rest on. `draft`: a plan for a later day, whose first figure is at dispatch time, not now. */
export function ConditionsLine({ plan, draft }: { plan: Plan; draft?: boolean }) {
  const c = plan.conditions;
  return (
    <p className="muted small">
      {draft ? "Outside at dispatch" : "Outside now"} {temperature(c.outsideNowC)}, high {temperature(c.outsideHighC)} ({c.weather === "forecast" ? (draft ? "the forecast for that day" : "today's forecast") : "typical for this month; the forecast could not be reached"}).
      {" "}Travel times use {c.traffic === "live" ? "Google traffic measured today" : "the usual traffic for the time of day"}.
    </p>
  );
}

/** How the overview groups deliveries. Remembered on this device. */
type View = "status" | "truck";
const VIEW_KEY = "coldchain-overview-view";
function savedView(): View {
  try { return localStorage.getItem(VIEW_KEY) === "truck" ? "truck" : "status"; } catch { return "status"; }
}

const stopped = (r: Route) => r.status === "Broken down" || r.status === "Cooling failed";

export function HomePage() {
  const state = useAsync(async () => {
    const [plan, problems, orders, trucks, meta] = await Promise.all([api.getPlan(), api.getProblems(), api.getOrders(), api.getTrucks(), api.getMeta()]);
    return { plan, problems, orders, trucks, meta };
  });
  useRefresh(state.reload, 30_000);
  const [view, setViewState] = useState<View>(savedView);
  const setView = (v: View) => { setViewState(v); try { localStorage.setItem(VIEW_KEY, v); } catch { /* storage blocked: the choice lasts until reload */ } };

  return (
    <AsyncView state={state}>{({ plan, problems, orders, trucks, meta }) => {
      if (plan.routes.length === 0) return <NoPlan title="Overview" plan={plan} orders={orders.filter((o) => o.due).length} trucks={trucks.length} onChanged={() => void state.reload()} />;
      const all = plan.routes.flatMap(drops);  // deliveries; collections are steps towards them
      const done = all.filter((s) => s.status === "done");
      const onTime = done.filter((s) => !s.late).length;
      const risky = all.filter((s) => s.risky).length;
      return (
        <>
          <section className="ov-hero">
            <div>
              <div className="eyebrow">{plan.date} · {plan.depotName}</div>
              <h1 className="ov-title display">{done.length} delivered.<br /><span className="text-accent">{all.length - done.length} on the way.</span></h1>
            </div>
            <div className="ov-side">
              <div className="seg" role="group" aria-label="Group deliveries">
                <button type="button" aria-pressed={view === "status"} onClick={() => setView("status")}>By status</button>
                <button type="button" aria-pressed={view === "truck"} onClick={() => setView("truck")}>By truck</button>
              </div>
              <div className="ov-stats">
                <div><div className="ov-stat display num">{done.length ? `${Math.round((onTime / done.length) * 100)}%` : "—"}</div><div className="muted small">On time</div></div>
                <div><div className={`ov-stat display num${risky ? " text-accent" : ""}`}>{risky}</div><div className="muted small">Risky trips</div></div>
                {plan.estimatedCost !== null && plan.estimatedCost !== undefined
                  ? <div><div className="ov-stat display num">{rupees(plan.estimatedCost)}</div><div className="muted small">Estimated cost</div></div>
                  : <div><div className="ov-stat display num">{plan.freshnessLostPct}%</div><div className="muted small">Freshness lost</div></div>}
              </div>
            </div>
          </section>

          {plan.outdated && (
            <Notice tone="warn"><div className="row-action"><span><b>Orders or trucks changed after the trucks left.</b> Today's plan does not include the changes yet.</span><LinkButton to="/plan" small>Review on the Plan screen</LinkButton></div></Notice>
          )}
          {plan.unplanned.length > 0 && <Notice tone="error"><b>Not in today's plan.</b> {plan.unplanned.join(" ")}</Notice>}
          <StaleNotice plan={plan} onChanged={() => void state.reload()} />
          <section className="ov-progress" aria-label="Progress of each truck">
            {plan.routes.map((r) => (
              <div key={r.truckId} className="ov-bar">
                <b>{r.truckId}</b>
                <div className="ov-bar__segs" role="img" aria-label={`${r.truckId}: ${r.stops.filter((s) => s.status === "done").length} of ${r.stops.length} delivered${stopped(r) ? `, ${r.status.toLowerCase()}` : ""}`}>
                  {r.stops.map((s) => <span key={s.number} className={`ov-seg ov-seg--${s.status === "done" ? "done" : s.status === "waiting" ? "stuck" : "open"}`} />)}
                </div>
                <span className="muted num right">{r.stops.filter((s) => s.status === "done").length}/{r.stops.length}</span>
              </div>
            ))}
          </section>

          {view === "status" ? <ByStatus plan={plan} problems={problems} dayStartsAt={meta.dayStartsAt} /> : <ByTruck plan={plan} />}
          <ConditionsLine plan={plan} />
        </>
      );
    }}</AsyncView>
  );
}

/** Cards shown per column. The columns stay level however busy the day is; the rest are a link away. */
const SHOWN = 4;

function Column({ title, n, tone, more, children }: { title: string; n: string; tone: "accent" | "strong" | "ok"; more?: ReactNode; children: ReactNode }) {
  return (
    <section className="ov-col">
      <div className="ov-col__head"><span className={`ov-dot ov-dot--${tone}`} /><h2>{title}</h2><span className="muted small num">{n}</span></div>
      {children}
      {more}
    </section>
  );
}

/** Every card on the board has the same shape: title and time, one or two lines of detail, and one link at the foot. */
function Card({ title, sub, meta, tone, children }: { title: string; sub: string; meta?: string; tone?: "warn" | "done"; children?: ReactNode }) {
  return (
    <article className={`ov-card${tone ? ` ov-card--${tone}` : ""}`}>
      <div className="row-between"><b className="ov-card__title" title={title}>{title}</b>{meta && <span className="muted small num nowrap">{meta}</span>}</div>
      <div className="muted small ov-card__sub" title={sub}>{sub}</div>
      {children && <div className="ov-card__foot">{children}</div>}
    </article>
  );
}

const More = ({ to, n, what }: { to: string; n: number; what: string }) => (n > 0 ? <Link to={to} className="ov-more">{n} more {what}</Link> : null);

function ByStatus({ plan, problems, dayStartsAt }: { plan: Plan; problems: Problem[]; dayStartsAt: string }) {
  const open = problems.filter((p) => p.options.length > 0 && !p.chosenOptionId);
  const noted = problems.filter((p) => p.options.length === 0);
  const decided = problems.filter((p) => p.chosenOptionId);
  const pairs = plan.routes.flatMap((r) => r.stops.map((s) => ({ r, s })));
  const watch = pairs.filter(({ s }) => s.status !== "done" && s.status !== "waiting" && (s.risky || s.late));
  const next = plan.routes.flatMap((r) => { const s = r.stops.find((x) => x.status === "next"); return s && !stopped(r) ? [{ r, s }] : []; }).sort((a, b) => dayMinutes(a.s.eta, dayStartsAt) - dayMinutes(b.s.eta, dayStartsAt));
  const later = pairs.filter(({ s }) => s.status === "later").length;
  const done = pairs.filter(({ s }) => s.status === "done" && !isCollect(s)).sort((a, b) => dayMinutes(b.s.deliveredAt ?? "00:00", dayStartsAt) - dayMinutes(a.s.deliveredAt ?? "00:00", dayStartsAt));
  const why = (s: Stop) => [s.late && "late", s.risky && `risk ${riskText(s.risk)}`].filter(Boolean).join(" · ");
  // Most urgent first: problems to decide, then reports, then decisions being carried out, then stops to keep an eye on.
  const attention: { kind: "problem" | "stop"; card: ReactNode }[] = [
    ...open.map((p) => ({ kind: "problem" as const, card: (
      <Card key={p.id} tone="warn" title={p.title} sub={p.summary} meta={p.raisedAt}>
        <Link to="/problems" className="ov-act">Decide: compare {p.options.length} options</Link>
      </Card>) })),
    ...noted.map((p) => ({ kind: "problem" as const, card: (
      <Card key={p.id} title={p.title} sub={`${p.summary} Nothing to decide; noted in the day report.`} meta={p.raisedAt}>
        <Link to="/problems" className="sig-link">See the report</Link>
      </Card>) })),
    ...decided.map((p) => ({ kind: "problem" as const, card: (
      <Card key={p.id} title={p.title} sub={`Decided: ${p.options.find((o) => o.id === p.chosenOptionId)?.name ?? "an option"}. The driver's phone has the new plan.`} meta={p.raisedAt}>
        <Link to="/live" className="sig-link">Follow it on the live map</Link>
      </Card>) })),
    ...watch.map(({ r, s }) => ({ kind: "stop" as const, card: (
      <Card key={`${r.truckId}-${s.number}`} tone="warn" title={stopTitle(s)} sub={`${r.truckId} · ${itemsLine(s.items)} · ${why(s)}${s.risky ? " · check the cooling" : ""}`} meta={s.eta}>
        <Link to="/plan" className="sig-link">See it on the plan</Link>
      </Card>) })),
  ];
  return (
    <div className="ov-board">
      <Column title="Needs attention" n={String(open.length + watch.length)} tone="accent"
        more={<More to={attention.length > SHOWN && attention[SHOWN].kind === "stop" && open.length + noted.length + decided.length <= SHOWN ? "/plan" : "/problems"} n={attention.length - SHOWN} what="to look at" />}>
        {attention.length === 0 && (
          <p className="ov-empty">Nothing needs you right now. When a driver reports a problem it appears here, with a button to decide what to do.</p>
        )}
        {attention.slice(0, SHOWN).map((a) => a.card)}
      </Column>
      <Column title="Next stops" n={later ? `${next.length} + ${later} later` : String(next.length)} tone="strong" more={<More to="/live" n={next.length - SHOWN} what="on the live map" />}>
        {next.length === 0 && <p className="ov-empty">No truck is on its way to a shop.</p>}
        {next.slice(0, SHOWN).map(({ r, s }) => {
          const n = r.stops.length, d = r.stops.filter((x) => x.status === "done").length;
          return (
            <Card key={r.truckId} title={stopTitle(s)} sub={`${s.area} · ${r.truckId} · ${itemsLine(s.items)}`} meta={s.eta}>
              <div className="ov-track"><div style={{ width: `${Math.round((d / n) * 100)}%` }} /></div>
            </Card>
          );
        })}
      </Column>
      <Column title="Delivered" n={String(done.length)} tone="ok" more={<More to="/summary" n={done.length - SHOWN} what="in the day report" />}>
        {done.length === 0 && <p className="ov-empty">Nothing delivered yet.</p>}
        {done.slice(0, SHOWN).map(({ r, s }) => (
          <Card key={`${r.truckId}-${s.number}`} tone="done" title={s.shop} sub={`${r.truckId} · ${itemsLine(s.items)}${s.late ? " · late" : ""}`} meta={s.deliveredAt ?? undefined}>
            {s.signed && <SignatureLink truckId={r.truckId} orderId={s.orderId} receivedBy={s.receivedBy} />}
          </Card>
        ))}
      </Column>
    </div>
  );
}

function ByTruck({ plan }: { plan: Plan }) {
  return (
    <div className="ov-lanes">
      {plan.routes.map((r) => {
        const d = r.stops.filter((s) => s.status === "done").length;
        return (
          <section key={r.truckId} className={`ov-lane${stopped(r) ? " ov-lane--stopped" : ""}`} aria-label={`Truck ${r.truckId}`}>
            <div className="ov-lane__head">
              <span className="ov-lane__icon" style={{ color: `color-mix(in srgb, ${r.color} 70%, var(--text))`, background: `color-mix(in srgb, ${r.color} 18%, transparent)` }}><Icon name="truck" size={18} /></span>
              <div className="grow"><div className="strong">{r.truckId}</div><div className="muted small">{r.driver} · {r.truckType}</div></div>
              <span className="small strong num">{d}/{r.stops.length}</span>
            </div>
            {stopped(r) && <LinkButton to="/problems" variant="accent" block small>{r.status} · decide</LinkButton>}
            {r.stops.map((s) => {
              const kind = s.status === "done" ? "done" : s.status === "waiting" ? "stuck" : s.status === "next" ? "next" : s.risky || s.late ? "risky" : "later";
              const tag = { done: "Done", stuck: "Waiting", next: "Next", risky: s.late ? "Late" : "Risky", later: "" }[kind];
              return (
                <div key={s.number} className={`ov-stop ov-stop--${kind}`}>
                  <span className="ov-stop__n num">{s.number}</span>
                  <div className="grow"><div className="ov-stop__name">{stopTitle(s)}</div><div className="ov-stop__time num">{s.status === "done" ? s.deliveredAt : s.eta}</div></div>
                  {kind === "done" ? <Icon name="check" size={16} /> : tag && <span className="ov-stop__tag">{tag}</span>}
                </div>
              );
            })}
          </section>
        );
      })}
    </div>
  );
}
