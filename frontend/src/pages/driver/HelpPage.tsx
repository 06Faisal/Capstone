import { useState } from "react";
import { report } from "@/lib/driverActions";
import { Icon } from "@/components/Icon";
import { Button, Field, LinkButton, Notice } from "@/components/ui";
import type { ProblemKind } from "@/api/types";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { useMyRoute } from "./shared";

/** The problems a driver can report. Add a line to offer another choice. `cargo`: only while goods are still on board. */
const KINDS: { id: ProblemKind; title: string; detail: string; cargo?: boolean }[] = [
  { id: "breakdown", title: "Truck broke down", detail: "The truck cannot move" },
  { id: "cooling", title: "Cooling stopped working", detail: "The cargo is getting warm", cargo: true },
  { id: "traffic", title: "Stuck in traffic", detail: "Road blocked or very slow", cargo: true },
  { id: "cannot-deliver", title: "Cannot deliver", detail: "Shop closed or refused the goods", cargo: true },
  { id: "other", title: "Something else", detail: "Write it in the box below" },
];
/** What the driver does next, once a report is sent. The office's decision shows on the Stops tab. */
const SENT: Record<ProblemKind, string> = {
  breakdown: "Stay with the truck. The office's decision appears on your Stops tab.",
  cooling: "Keep the doors shut. The office's decision appears on your Stops tab.",
  traffic: "Drive on carefully. If the stop order changes, your Stops tab shows it.",
  "cannot-deliver": "This shop moved to the end of your list, so you can go on to the next one. The office decides what happens with its goods.",
  other: "The office may call you.",
};
/** The office number for the call button, for example VITE_OFFICE_PHONE=+918012345678. Without it the button is not shown. */
const OFFICE_PHONE = /^\+?[0-9]{6,15}$/.test(import.meta.env.VITE_OFFICE_PHONE ?? "") ? `tel:${import.meta.env.VITE_OFFICE_PHONE}` : "";

export function HelpPage() {
  const truck = useMyTruck();
  const route = useMyRoute().data;
  // Once every delivery is made there is nothing on board, so only problems with the truck itself can be reported.
  const allDone = Boolean(route && route.stops.length > 0 && route.stops.every((s) => s.status === "done"));
  const kinds = allDone ? KINDS.filter((k) => !k.cargo) : KINDS;
  const [kind, setKind] = useState<ProblemKind>(KINDS[0].id);
  const [note, setNote] = useState("");
  const [sent, setSent] = useState<ProblemKind | null>(null);
  const [queued, setQueued] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const current = kinds.find((k) => k.id === kind) ?? kinds[0];

  async function send() {
    setBusy(true); setError("");
    try { const outcome = await report(truck, current.id, note.trim(), current.title); setSent(current.id); setQueued(!outcome.sent); } catch (e) { setError((e as Error).message); }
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
          <Button block large disabled={Boolean(sent) || !truck} onClick={() => setConfirming(true)}>{sent ? "Sent to the office" : `Send: ${current.title}`}</Button>
        )}
        {OFFICE_PHONE && <LinkButton to={OFFICE_PHONE} variant="secondary" block><Icon name="phone" size={18} />Call the office</LinkButton>}
      </>}>
      {sent && (queued
        ? <Notice tone="warn"><b>No signal: saved on this phone.</b> It is sent by itself when there is signal. If it is urgent, call the office.</Notice>
        : <Notice tone="ok"><b>The office has been told.</b> {SENT[sent]}</Notice>)}
      {error && <Notice tone="error">{error}</Notice>}
      {allDone
        ? <Notice tone="ok"><b>Every delivery is done.</b> You can still report a problem with the truck on the way back.</Notice>
        : <p className="muted">Select what happened. The office is told straight away.</p>}
      {kinds.map((k) => (
        <button key={k.id} type="button" className="option" aria-pressed={k.id === current.id} onClick={() => { setKind(k.id); setSent(null); setConfirming(false); }}>
          <span className="strong" style={{ display: "block" }}>{k.title}</span><span className="muted small">{k.detail}</span>
        </button>
      ))}
      <Field label="Anything to add?" hint="Optional.">{(id) => <textarea id={id} className="input" rows={2} maxLength={500} placeholder="Flat tyre, near the bus stand" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
    </DriverScreen>
  );
}
