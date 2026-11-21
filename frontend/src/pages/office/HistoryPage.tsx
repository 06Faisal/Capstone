import { useState, type ReactNode } from "react";
import { api } from "@/api";
import type { HistoryDay, HistoryDelivery, MissedDelivery } from "@/api/types";
import { SignatureLink } from "@/components/SignaturePad";
import { AsyncView, Button, Notice, PageHeader, Pager, Panel, Tag, TextInput } from "@/components/ui";
import { download, toCsv } from "@/lib/csv";
import { count, rupees } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import { usePage } from "@/lib/usePage";

const ROWS_PER_PAGE = 10;

/** Days filed before each missed delivery was kept as its own row hold one line each: "Shop (product, product)". */
function missedOf(day: HistoryDay): MissedDelivery[] {
  if (day.missed.length || !day.notDelivered.length) return day.missed;
  return day.notDelivered.map((line, i) => {
    const m = /^(.*) \((.*)\)$/.exec(line);
    return { orderId: `line-${i}`, shop: m ? m[1] : line, address: "", truckId: "", driver: "", window: "", products: m ? m[2].split(", ") : [] };
  });
}

const has = (q: string, ...texts: string[]) => !q || texts.some((t) => t.toLowerCase().includes(q));
const matchDelivered = (q: string) => (d: HistoryDelivery) => has(q, d.shop, d.address, d.truckId, d.driver, d.receivedBy, ...d.lines.map((l) => l.name));
const matchMissed = (q: string) => (m: MissedDelivery) => has(q, m.shop, m.address, m.truckId, m.driver, ...m.products);

/** One part of a day (delivered, not delivered, problems) that opens and closes, with its count in the heading. */
function Section({ title, n, open, children }: { title: string; n: number; open: boolean; children: ReactNode }) {
  return (
    <details open={open} className="history-day">
      <summary><span className="strong">{title}</span> <span className="muted num">{n}</span></summary>
      {children}
    </details>
  );
}

function DeliveredTable({ dayId, rows: all }: { dayId: string; rows: HistoryDelivery[] }) {
  const { rows, pager } = usePage(all, ROWS_PER_PAGE);
  if (all.length === 0) return <p className="empty">Nothing was delivered.</p>;
  return (
    <>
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
                  <td>{d.signed ? <SignatureLink historyId={dayId === "today" ? undefined : dayId} truckId={d.truckId} orderId={d.orderId} receivedBy={d.receivedBy} /> : d.receivedBy}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Pager {...pager} noun="deliveries" />
    </>
  );
}

function MissedTable({ rows: all }: { rows: MissedDelivery[] }) {
  const { rows, pager } = usePage(all, ROWS_PER_PAGE);
  const detailed = all.some((m) => m.truckId);  // days filed before trucks were kept for these have names and products only
  return (
    <>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Shop</th>{detailed && <th>Truck</th>}{detailed && <th>Delivery time</th>}<th>Products</th></tr></thead>
          <tbody>
            {rows.map((m) => (
              <tr key={`${m.truckId}-${m.orderId}`}>
                <td><div className="strong">{m.shop}</div>{m.address && <div className="muted small">{m.address}</div>}</td>
                {detailed && <td className="nowrap">{m.truckId}<div className="muted small">{m.driver}</div></td>}
                {detailed && <td className="nowrap num">{m.window}</td>}
                <td>{m.products.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager {...pager} noun="deliveries" />
    </>
  );
}

/** One row per product handed over: what an auditor or the accounts team needs, in a spreadsheet. */
function deliveriesCsv(day: HistoryDay) {
  const rows = day.delivered.flatMap((d) => d.lines.map((l) => [day.date, d.time, d.shop, d.address, d.truckId, d.driver, l.name, l.delivered, l.expected, l.unit,
    d.window, d.late ? "late" : "on time", d.damaged ? "yes" : "no", d.receivedBy, d.signed ? "yes" : "no"]));
  const missed = missedOf(day).flatMap((m) => m.products.map((p) => [day.date, "", m.shop, m.address, m.truckId, m.driver, p, 0, "", "", m.window, "not delivered", "", "", ""]));
  download(`deliveries-${day.date}.csv`, toCsv(["date", "time", "shop", "address", "truck", "driver", "product", "delivered", "ordered", "unit", "window", "status", "damaged", "received by", "signed"], [...rows, ...missed]));
}

/** Every temperature the drivers read, per truck, with the truck's setting and the limit for its goods (a cold-chain record). */
function temperaturesCsv(day: HistoryDay) {
  const rows = day.temperatures.flatMap((t) => t.readings.map((r) => [day.date, r.time, t.truckId, t.driver, r.tempC, t.setTemp, t.maxTemp, r.tooWarm ? "too warm" : "ok"]));
  download(`temperatures-${day.date}.csv`, toCsv(["date", "time", "truck", "driver", "reading °C", "set to °C", "limit °C", "status"], rows));
}

function DayPanel({ day, query, first }: { day: HistoryDay; query: string; first: boolean }) {
  const delivered = day.delivered.filter(matchDelivered(query));
  const missed = missedOf(day).filter(matchMissed(query));
  const searching = Boolean(query);
  return (
    <Panel flush actions={
      <span className="row-tight">
        <Button variant="secondary" small onClick={() => deliveriesCsv(day)}>Deliveries CSV</Button>
        {day.temperatures.length > 0 && <Button variant="secondary" small onClick={() => temperaturesCsv(day)}>Temperatures CSV</Button>}
      </span>
    } title={
      <span className="row-tight"><span>{day.label}</span>
        <span className="muted small" style={{ fontWeight: 400 }}>
          {count(day.delivered.length, "delivery", "deliveries")}{missedOf(day).length > 0 && ` · ${missedOf(day).length} not delivered`} · {day.km} km · {rupees(day.cost)}
        </span></span>
    }>
      <Section title="Delivered" n={delivered.length} open={first || searching}><DeliveredTable dayId={day.id} rows={delivered} /></Section>
      {missed.length > 0 && <Section title="Not delivered" n={missed.length} open={searching}><MissedTable rows={missed} /></Section>}
      {day.problems.length > 0 && !searching && (
        <Section title="Problems" n={day.problems.length} open={first}>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Time</th><th>What happened</th><th>Outcome</th></tr></thead>
              <tbody>{day.problems.map((p) => <tr key={p.time + p.title}><td className="nowrap num">{p.time}</td><td>{p.title}</td><td>{p.outcome}</td></tr>)}</tbody>
            </table>
          </div>
        </Section>
      )}
    </Panel>
  );
}

/** Finished days: every delivery with who received and signed it, what was not delivered, and the problems of the day. */
export function HistoryPage() {
  // Today first (what has been delivered so far), then the filed days.
  const state = useAsync(async () => { const [today, past] = await Promise.all([api.getToday(), api.getHistory()]); return [today, ...past]; });
  const [query, setQuery] = useState("");
  return (
    <AsyncView state={state}>{(days) => {
      const q = query.trim().toLowerCase();
      const shown = days.filter((day) => q
        ? day.delivered.some(matchDelivered(q)) || missedOf(day).some(matchMissed(q))
        : day.id !== "today" || day.delivered.length > 0 || day.problems.length > 0);
      return (
        <>
          <PageHeader title="History" subtitle="Every delivery with what was handed over and who signed for it. Today is shown as it happens; each finished day is filed below." />
          {days.length > 0 && (
            <label className="history-search"><span className="visually-hidden">Search the history</span>
              <TextInput type="search" placeholder="Search by shop, product, truck, driver or receiver" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
          )}
          {days.length === 1 && days[0].delivered.length === 0 && <Notice>Nothing has been delivered yet. Deliveries appear here as soon as the receiver signs.</Notice>}
          {days.length > 0 && q && shown.length === 0 && <Notice>Nothing matches “{query}”.</Notice>}
          {shown.map((day, i) => <DayPanel key={day.id} day={day} query={q} first={i === 0} />)}
        </>
      );
    }}</AsyncView>
  );
}
