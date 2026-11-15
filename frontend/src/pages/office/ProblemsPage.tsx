import { useState } from "react";
import { api } from "@/api";
import { AsyncView, Badge, Button, Card, Notice, PageHeader } from "@/components/ui";
import { rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

export function ProblemsPage() {
  const state = useAsync(() => api.getProblems());
  const [picked, setPicked] = useState<string>();
  return (
    <AsyncView state={state}>{(problems) => {
      // The one waiting for a decision comes first; otherwise the latest report.
      const problem = problems.find((p) => p.options.length > 0 && !p.chosenOptionId) ?? problems[0];
      if (!problem) return <><PageHeader title="Problems" /><Notice>Nothing needs your attention right now.</Notice></>;
      const others = problems.filter((p) => p.id !== problem.id);
      const earlier = others.length > 0 && (
        <Card label="Earlier today">
          <h2>Earlier today</h2>
          <div className="divided" style={{ marginTop: 8 }}>
            {others.map((p) => (
              <div key={p.id} className="row">
                <span className="muted" style={{ flex: "0 0 52px" }}>{p.raisedAt}</span>
                <div style={{ flex: "1 1 240px" }}><div className="strong">{p.title}</div><div className="muted small">{p.summary}</div></div>
                <span className="muted small">{p.chosenOptionId ? `Chose: ${p.options.find((o) => o.id === p.chosenOptionId)?.name}` : p.options.length ? "Waiting for a choice" : "Noted"}</span>
              </div>
            ))}
          </div>
        </Card>
      );
      if (problem.options.length === 0) {
        return (
          <>
            <PageHeader title={problem.title} subtitle={`Reported at ${problem.raisedAt}.`} />
            <Notice>{problem.summary} There is nothing to re-plan for this; call the driver if needed.</Notice>
            {earlier}
          </>
        );
      }
      const current = problem.options.find((o) => o.id === (problem.chosenOptionId ?? picked)) ?? problem.options.find((o) => o.recommended) ?? problem.options[0];
      const decided = Boolean(problem.chosenOptionId);
      return (
        <>
          <PageHeader title={`${problem.title}. Choose what to do.`} subtitle={`${problem.summary} The app worked out how each choice would turn out, using the traffic and weather right now.`} />
          {decided && <Notice><b>Done.</b> You chose “{current.name}”. The drivers have the new instructions.</Notice>}
          <div className="grid-auto" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
            {problem.options.map((o) => {
              const on = o.id === current.id;
              return (
                <button key={o.id} type="button" className="choice" aria-pressed={on} disabled={decided} onClick={() => setPicked(o.id)}
                  style={{ textAlign: "left", background: "var(--surface)", border: `3px solid ${on ? "var(--primary)" : "var(--ice-300)"}`, borderRadius: "var(--radius-lg)", padding: 20, cursor: decided ? "default" : "pointer" }}>
                  <span className="stack-sm">
                    <span className="row-between"><h2>{o.name}</h2>{o.recommended && <Badge tone="primary">Suggested</Badge>}</span>
                    <span className="muted" style={{ minHeight: 66 }}>{o.description}</span>
                    <span><span className="muted small" style={{ display: "block" }}>Estimated cost</span><span className="big-number">{rupees(o.estimatedCost)}</span></span>
                    <span><b>{o.onTime}</b> deliveries on time</span>
                    <span>Total delay: <b>{o.totalDelay}</b></span>
                    <span>Extra driving: <b>{o.extraKm ? `${o.extraKm} km` : "none"}</b></span>
                    <span className="strong" style={{ color: on ? "var(--primary)" : "var(--muted)" }}>{on ? "Chosen" : "Tap to choose"}</span>
                  </span>
                </button>
              );
            })}
          </div>
          <div className="split">
            <div className="main">
              <Card label="Effect on deliveries">
                <h2>If you choose “{current.name}”</h2>
                <div className="divided" style={{ marginTop: 8 }}>
                  {current.effects.map((e) => (
                    <div key={e.place} className="row">
                      <div style={{ flex: "1 1 220px" }}><div className="strong">{e.place}</div><div className="muted small">{e.product} · shop accepts until {e.closes}</div></div>
                      <div>Arrives <b>{e.eta}</b></div>
                      <Badge tone={e.late ? "warn" : "ok"}>{e.late ? "Late" : "On time"}</Badge>
                      <span className="muted">Freshness: {e.freshness}</span>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
            <div className="side">
              <Card label="Confirm">
                <div className="stack">
                  <h2>Confirm</h2>
                  <p className="muted">{current.note}</p>
                  <Button block disabled={decided} onClick={() => void api.chooseOption(problem.id, current.id).then(state.reload)}>Do this: {current.name}</Button>
                  <p className="muted small">The drivers get the new instructions on their phones straight away.</p>
                </div>
              </Card>
            </div>
          </div>
          {earlier}
        </>
      );
    }}</AsyncView>
  );
}
