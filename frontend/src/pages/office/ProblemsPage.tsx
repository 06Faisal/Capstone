import { useState } from "react";
import { api } from "@/api";
import { AsyncView, Button, Notice, PageHeader, Panel, Tag } from "@/components/ui";
import { DriverRequests } from "@/components/DriverRequests";
import { rupees } from "@/lib/format";
import { useAsync, useRefresh } from "@/lib/useAsync";

export function ProblemsPage() {
  const state = useAsync(() => api.getProblems());
  useRefresh(state.reload, 15_000);  // a driver's report appears without reloading the page
  const [picked, setPicked] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function choose(problemId: string, optionId: string) {
    setBusy(true); setError("");
    try { await api.chooseOption(problemId, optionId); } catch (e) { setError((e as Error).message); }
    setBusy(false);
    await state.reload();
  }

  return (
    <>
    <DriverRequests />
    <AsyncView state={state}>{(problems) => {
      // The one waiting for a decision comes first; otherwise the latest report.
      const problem = problems.find((p) => p.options.length > 0 && !p.chosenOptionId) ?? problems[0];
      if (!problem) return <><PageHeader title="Problems" subtitle="Reports from drivers appear here, with the options worked out for each." /><Notice>Nothing needs your attention right now.</Notice></>;
      const others = problems.filter((p) => p.id !== problem.id);
      const earlier = others.length > 0 && (
        <Panel title="Earlier today" flush>
          <table className="table">
            <thead><tr><th>Time</th><th>What happened</th><th>Outcome</th></tr></thead>
            <tbody>
              {others.map((p) => (
                <tr key={p.id}>
                  <td className="nowrap">{p.raisedAt}</td>
                  <td><div className="strong">{p.title}</div><div className="muted small">{p.summary}</div></td>
                  <td>{p.chosenOptionId ? `Chose: ${p.options.find((o) => o.id === p.chosenOptionId)?.name}` : p.options.length ? <Tag tone="warn">Waiting for a choice</Tag> : "Noted"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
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
      const cell = (id: string) => (id === current.id ? "is-picked" : undefined);
      return (
        <>
          <PageHeader title={problem.title} subtitle={`Reported at ${problem.raisedAt}. ${problem.summary} Each option below was worked out with the traffic and weather right now.`} />
          {error && <Notice tone="error">{error}</Notice>}
          {decided && <Notice tone="ok"><b>Decided.</b> You chose “{current.name}”. The drivers have the new instructions.</Notice>}
          <Panel title={decided ? "The options that were compared" : "Compare the options"} flush>
            <div className="table-wrap">
              <table className="compare" style={{ minWidth: 170 + problem.options.length * 220 }}>
                <thead>
                  <tr>
                    <th scope="col"><span className="visually-hidden">Measure</span></th>
                    {problem.options.map((o) => (
                      <th key={o.id} scope="col" className={cell(o.id)}>
                        <div className="row-between">{o.name}{o.recommended && <Tag tone="ok">Suggested</Tag>}</div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr><th scope="row">What happens</th>{problem.options.map((o) => <td key={o.id} className={cell(o.id)}>{o.description}</td>)}</tr>
                  {problem.options.some((o) => o.estimatedCost !== null && o.estimatedCost !== undefined) &&
                    <tr><th scope="row">Estimated cost</th>{problem.options.map((o) => <td key={o.id} className={`${cell(o.id) ?? ""} strong`}>{o.estimatedCost !== null && o.estimatedCost !== undefined ? rupees(o.estimatedCost) : "—"}</td>)}</tr>}
                  <tr><th scope="row">Freshness lost</th>{problem.options.map((o) => <td key={o.id} className={cell(o.id)}>{o.freshnessLostPct}%</td>)}</tr>
                  <tr><th scope="row">Deliveries on time</th>{problem.options.map((o) => <td key={o.id} className={cell(o.id)}>{o.onTime}</td>)}</tr>
                  <tr><th scope="row">Total delay</th>{problem.options.map((o) => <td key={o.id} className={cell(o.id)}>{o.totalDelay}</td>)}</tr>
                  <tr><th scope="row">Extra driving</th>{problem.options.map((o) => <td key={o.id} className={cell(o.id)}>{o.extraKm ? `${o.extraKm} km` : "None"}</td>)}</tr>
                  {!decided && (
                    <tr>
                      <th scope="row"><span className="visually-hidden">Select</span></th>
                      {problem.options.map((o) => (
                        <td key={o.id} className={cell(o.id)}>
                          {o.id === current.id ? <span className="strong">Selected</span> : <Button variant="secondary" small onClick={() => setPicked(o.id)}>Select</Button>}
                        </td>
                      ))}
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Panel>
          <div className="split">
            <Panel title={`Effect on deliveries: ${current.name}`} flush>
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Shop</th><th>Accepts until</th><th>Arrives</th><th>On time</th><th>Freshness</th></tr></thead>
                  <tbody>
                    {current.effects.map((e) => (
                      <tr key={`${e.place}-${e.product}`}>
                        <td><div className="strong">{e.place}</div><div className="muted small">{e.product}</div></td>
                        <td className="nowrap">{e.closes}</td>
                        <td className="strong nowrap">{e.eta}</td>
                        <td><Tag tone={e.late ? "warn" : "ok"}>{e.late ? "Late" : "On time"}</Tag></td>
                        <td>{e.freshness}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
            {!decided && (
              <Panel title="Confirm">
                <div className="stack">
                  <p>{current.note}</p>
                  <Button block disabled={busy} onClick={() => void choose(problem.id, current.id)}>{busy ? "Sending…" : `Confirm: ${current.name}`}</Button>
                  <p className="muted small">The drivers get the new instructions on their phones straight away.</p>
                </div>
              </Panel>
            )}
          </div>
          {earlier}
        </>
      );
    }}</AsyncView>
    </>
  );
}
