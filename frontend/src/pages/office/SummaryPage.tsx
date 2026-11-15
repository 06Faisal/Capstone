import { api } from "@/api";
import { AsyncView, Button, Card, PageHeader, Stat } from "@/components/ui";
import { rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

export function SummaryPage() {
  const state = useAsync(() => api.getSummary());
  return (
    <AsyncView state={state}>{(s) => (
      <>
        <PageHeader title="End of day" subtitle="How today went, in plain numbers." actions={<Button onClick={() => window.print()}>Print or save today's report</Button>} />
        <div className="grid-auto">
          <Stat label="Deliveries made" value={s.delivered} />
          <Stat label="On time" value={s.onTime} />
          <Stat label="Arrived fresh" value={s.fresh} tone="ok" />
          <Stat label="Cost of the day" value={rupees(s.cost)} note={s.costNote} />
        </div>
        <div className="split">
          <div className="main">
            <Card label="What happened today">
              <h2>What happened today</h2>
              <div className="divided" style={{ marginTop: 8 }}>{s.events.map((e) => <div key={e.time}><div className="strong">{e.time} · {e.title}</div><div className="muted">{e.detail}</div></div>)}</div>
            </Card>
          </div>
          <div className="side">
            <Card label="Each truck">
              <h2>Each truck</h2>
              <div className="divided" style={{ marginTop: 8 }}>{s.trucks.map((t) => <div key={t.id} className="row-between"><b>{t.id}</b><span>{t.text}</span></div>)}</div>
            </Card>
          </div>
        </div>
      </>
    )}</AsyncView>
  );
}
