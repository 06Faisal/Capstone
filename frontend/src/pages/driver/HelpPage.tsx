import { useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { Button, Field, LinkButton, Notice } from "@/components/ui";
import type { ProblemKind } from "@/api/types";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";

/** The problems a driver can report. Add a line to offer another choice. */
const KINDS: { id: ProblemKind; title: string; detail: string }[] = [
  { id: "breakdown", title: "Truck broke down", detail: "The truck cannot move" },
  { id: "cooling", title: "Cooling stopped working", detail: "The cargo is getting warm" },
  { id: "traffic", title: "Stuck in traffic", detail: "Road blocked or very slow" },
  { id: "cannot-deliver", title: "Cannot deliver", detail: "Shop closed or refused the goods" },
  { id: "other", title: "Something else", detail: "Write it in the box below" },
];
/** The office number for the call button, for example VITE_OFFICE_PHONE=+918012345678. Without it the button is not shown. */
const OFFICE_PHONE = /^\+?[0-9]{6,15}$/.test(import.meta.env.VITE_OFFICE_PHONE ?? "") ? `tel:${import.meta.env.VITE_OFFICE_PHONE}` : "";

export function HelpPage() {
  const truck = useMyTruck();
  const [kind, setKind] = useState<ProblemKind>(KINDS[0].id);
  const [note, setNote] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const current = KINDS.find((k) => k.id === kind)!;

  async function send() {
    setBusy(true); setError("");
    try { await api.reportProblem(truck, kind, note.trim()); setSent(true); } catch (e) { setError((e as Error).message); }
    setBusy(false); setConfirming(false);
  }

  return (
    <DriverScreen title="Report a problem" subtitle={truck ? `Truck ${truck}` : "Choose your truck on the Truck tab first"}
      action={<>
        {confirming ? (
          <div className="confirm" role="alertdialog" aria-labelledby="confirm-title">
            <div id="confirm-title" className="strong">Send “{current.title}” to the office?</div>
            {note.trim() && <div className="muted small">Note: {note.trim()}</div>}
            <div className="grid-2">
              <Button variant="secondary" large disabled={busy} onClick={() => setConfirming(false)}>Go back</Button>
              <Button variant="accent" large disabled={busy} onClick={() => void send()}>{busy ? "Sending…" : "Confirm"}</Button>
            </div>
          </div>
        ) : (
          <Button block large disabled={sent || !truck} onClick={() => setConfirming(true)}>{sent ? "Sent to the office" : `Send: ${current.title}`}</Button>
        )}
        {OFFICE_PHONE && <LinkButton to={OFFICE_PHONE} variant="secondary" block><Icon name="phone" size={18} />Call the office</LinkButton>}
      </>}>
      {sent && <Notice tone="ok"><b>The office has been told.</b> Stay with the truck; instructions will appear here.</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <p className="muted">Select what happened. The office is told straight away.</p>
      {KINDS.map((k) => (
        <button key={k.id} type="button" className="option" aria-pressed={k.id === kind} onClick={() => { setKind(k.id); setSent(false); setConfirming(false); }}>
          <span className="strong" style={{ display: "block" }}>{k.title}</span><span className="muted small">{k.detail}</span>
        </button>
      ))}
      <Field label="Anything to add?" hint="Optional.">{(id) => <textarea id={id} className="input" rows={2} maxLength={500} placeholder="Flat tyre, near the bus stand" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
    </DriverScreen>
  );
}
