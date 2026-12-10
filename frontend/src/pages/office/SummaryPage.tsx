import { api } from "@/api";
import { AsyncView, Button, Figure, Figures, PageHeader, Panel } from "@/components/ui";
import { rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

export function SummaryPage() {
  const state = useAsync(() => api.getSummary());
  return (
    <AsyncView state={state}>{(s) => (
      <>
        <PageHeader title="Day report" subtitle="How today went so far." actions={<Button variant="secondary" onClick={() => window.print()}>Print or save as PDF</Button>} />
        <Figures>
          <Figure label="Deliveries made" value={s.delivered} />
          <Figure label="On time" value={s.onTime} />
          <Figure label="Arrived fresh" value={s.fresh} />
          {s.cost !== null && s.cost !== undefined
            ? <Figure label="Cost of the day" value={rupees(s.cost)} note={s.costNote} />
            : <Figure label="Freshness lost" value={`${s.freshnessLostPct}%`} note={s.costNote} />}
        </Figures>
        <div className="split">
          <Panel title="What happened" flush>
            {s.events.length === 0 ? <p className="empty">Nothing has been recorded yet today.</p> : (
              <table className="table">
                <tbody>{s.events.map((e, i) => <tr key={i}><td className="nowrap" style={{ width: 70 }}>{e.time}</td><td><div className="strong">{e.title}</div><div className="muted">{e.detail}</div></td></tr>)}</tbody>
              </table>
            )}
          </Panel>
          <Panel title="Each truck" flush>
            {s.trucks.length === 0 ? <p className="empty">No trucks were on a route today.</p> : (
              <table className="table"><tbody>{s.trucks.map((t) => <tr key={t.id}><td className="strong nowrap">{t.id}</td><td>{t.text}</td></tr>)}</tbody></table>
            )}
          </Panel>
        </div>
      </>
    )}</AsyncView>
  );
}
