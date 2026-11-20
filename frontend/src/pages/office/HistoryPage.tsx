import { useState } from "react";
import { api } from "@/api";
import type { HistoryDay } from "@/api/types";
import { SignatureLink } from "@/components/SignaturePad";
import { AsyncView, Notice, PageHeader, Panel, Tag, TextInput } from "@/components/ui";
import { count, rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

/** Finished days: every delivery with who received and signed it, what was left over, and the problems of the day. */
export function HistoryPage() {
  // Today first (what has been delivered so far), then the filed days.
  const state = useAsync(async () => { const [today, past] = await Promise.all([api.getToday(), api.getHistory()]); return [today, ...past]; });
  const [query, setQuery] = useState("");
  return (
    <AsyncView state={state}>{(days) => {
      const q = query.trim().toLowerCase();
      const match = (d: HistoryDay["delivered"][number]) => !q || [d.shop, d.address, d.truckId, d.driver, d.receivedBy, ...d.lines.map((l) => l.name)].some((x) => x.toLowerCase().includes(q));
      const shown = days.map((day) => ({ day, rows: day.delivered.filter(match) })).filter((x) => !q || x.rows.length > 0);
      return (
        <>
          <PageHeader title="History" subtitle="Every delivery with what was handed over and who signed for it. Today is shown as it happens; each finished day is filed below." />
          {days.length > 0 && (
            <label className="history-search"><span className="visually-hidden">Search the history</span>
              <TextInput type="search" placeholder="Search by shop, product, truck, driver or receiver" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
          )}
          {days.length === 1 && days[0].delivered.length === 0 && <Notice>Nothing has been delivered yet. Deliveries appear here as soon as the receiver signs.</Notice>}
          {days.length > 0 && shown.length === 0 && <Notice>No delivery matches “{query}”.</Notice>}
          {shown.filter(({ day }) => day.id !== "today" || day.delivered.length > 0 || day.problems.length > 0).map(({ day, rows }, i) => (
            <Panel key={day.id} flush title={
              <span className="row-tight"><span>{day.label}</span>
                <span className="muted small" style={{ fontWeight: 400 }}>{count(day.delivered.length, "delivery", "deliveries")} · {day.km} km · {rupees(day.cost)}</span></span>
            }>
              <details open={i === 0 || Boolean(q)} className="history-day">
                <summary>Show the deliveries</summary>
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Delivered</th><th>Shop</th><th>Truck</th><th>Handed over</th><th>Received by</th></tr></thead>
                    <tbody>
                      {rows.map((d) => {
                        const short = d.lines.filter((l) => l.delivered < l.expected);
                        return (
                          <tr key={`${d.truckId}-${d.orderId}`}>
                            <td className="nowrap"><div className="strong num">{d.time}</div>{d.late ? <Tag tone="warn">Late</Tag> : <span className="muted small">{d.window}</span>}</td>
                            <td><div className="strong">{d.shop}</div><div className="muted small">{d.address}</div></td>
                            <td className="nowrap">{d.truckId}<div className="muted small">{d.driver}</div></td>
                            <td>{d.lines.map((l) => <div key={l.name}>{l.name}: <span className={l.delivered < l.expected ? "text-warn strong" : ""}>{l.delivered} of {l.expected} {l.unit}</span></div>)}
                              {(short.length > 0 || d.damaged) && <div className="small text-warn">{d.damaged ? "Damage reported" : "Less than ordered"}</div>}</td>
                            <td>{d.signed ? <SignatureLink historyId={day.id === "today" ? undefined : day.id} truckId={d.truckId} orderId={d.orderId} receivedBy={d.receivedBy} /> : d.receivedBy}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {(day.notDelivered.length > 0 || day.problems.length > 0) && (
                  <div className="history-notes">
                    {day.notDelivered.length > 0 && <div><div className="strong">Not delivered</div><div className="muted">{day.notDelivered.join(", ")}</div></div>}
                    {day.problems.length > 0 && <div><div className="strong">Problems</div>{day.problems.map((p) => <div key={p.time + p.title} className="muted"><span className="num">{p.time}</span> {p.title}. {p.outcome}.</div>)}</div>}
                  </div>
                )}
              </details>
            </Panel>
          ))}
        </>
      );
    }}</AsyncView>
  );
}
