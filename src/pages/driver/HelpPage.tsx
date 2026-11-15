import { useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { Button, Field, LinkButton, Notice } from "@/components/ui";
import { DriverScreen, MY_TRUCK } from "@/layout/DriverLayout";

/** The problems a driver can report. Add a line to offer another choice. */
const KINDS = [
  { id: "breakdown", title: "Truck broke down", detail: "The truck cannot move" },
  { id: "cooling", title: "Cooling stopped working", detail: "The cargo is getting warm" },
  { id: "traffic", title: "Stuck in traffic", detail: "Road blocked or very slow" },
  { id: "cannot-deliver", title: "Cannot deliver", detail: "Shop closed or refused the goods" },
  { id: "other", title: "Something else", detail: "Write it in the box below" },
];
const OFFICE_PHONE = "tel:+910000000000";

export function HelpPage() {
  const [kind, setKind] = useState(KINDS[0].id);
  const [note, setNote] = useState("");
  const [sent, setSent] = useState(false);
  const current = KINDS.find((k) => k.id === kind)!;
  return (
    <DriverScreen title="Report a problem" subtitle={`Truck ${MY_TRUCK}`}
      action={<>
        <Button block large variant="warn" disabled={sent} onClick={() => void api.reportProblem(MY_TRUCK, kind, note).then(() => setSent(true))}>{sent ? "Sent to the office" : `Send: ${current.title}`}</Button>
        <LinkButton to={OFFICE_PHONE} variant="secondary" block><Icon name="phone" />Call the office</LinkButton>
      </>}>
      {sent && <Notice><b>The office has been told.</b> Stay with the truck; they will send instructions here.</Notice>}
      <p className="muted">Tap what happened. The office is told straight away.</p>
      {KINDS.map((k) => (
        <button key={k.id} type="button" className="choice" aria-pressed={k.id === kind} onClick={() => { setKind(k.id); setSent(false); }}
          style={{ textAlign: "left", padding: "13px 14px", borderRadius: 12, cursor: "pointer", background: k.id === kind ? "var(--ice-200)" : "var(--surface)", border: `2px solid ${k.id === kind ? "var(--primary)" : "var(--ice-300)"}` }}>
          <b style={{ display: "block" }}>{k.title}</b><span className="muted small">{k.detail}</span>
        </button>
      ))}
      <Field label="Anything to add? (optional)">{(id) => <textarea id={id} className="input" rows={2} placeholder="e.g. flat tyre, near the bus stand" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
    </DriverScreen>
  );
}
