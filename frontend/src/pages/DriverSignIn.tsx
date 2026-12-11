import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "@/api";
import type { SignInTicket } from "@/api/types";
import { Button, Field, Notice, TextInput } from "@/components/ui";
import { setMyTruck, useMyTruck } from "@/lib/myTruck";

/** The request this phone is waiting on, kept so a reload or a closed screen keeps waiting. */
const WAITING = "coldchain-sign-in-request";

type Waiting = SignInTicket & { until: number };

function readWaiting(): Waiting | null {
  try {
    const w = JSON.parse(sessionStorage.getItem(WAITING) ?? "null") as Waiting | null;
    return w && w.until > Date.now() ? w : null;
  } catch { return null; }
}
function keepWaiting(w: Waiting | null) {
  try { if (w) sessionStorage.setItem(WAITING, JSON.stringify(w)); else sessionStorage.removeItem(WAITING); } catch { /* storage blocked */ }
}

/** A code sent in the office's link (…/driver?truck=KA-01#code=K7MP-3QXA): read once, then taken out of the address. */
function codeFromLink(): string {
  const code = new URLSearchParams(window.location.hash.replace(/^#/, "")).get("code") ?? "";
  if (code) history.replaceState(null, "", window.location.pathname + window.location.search);
  return /^[A-Za-z0-9 -]{4,20}$/.test(code) ? code : "";
}

/**
 * A driver signs in without typing a code: they enter the truck number and ask the office, which lets the phone in.
 * A code from the office still works (typed, or in a link that signs in with one tap). Both work once, for 5 minutes.
 */
export function DriverSignIn({ onSignedIn, onOffice }: { onSignedIn: () => void; onOffice: () => void }) {
  const lastTruck = useMyTruck();
  const [truck, setTruck] = useState(lastTruck);
  const [waiting, setWaiting] = useState<Waiting | null>(readWaiting);
  const [withCode, setWithCode] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());
  const linkCode = useRef(codeFromLink());

  // One tap on the office's link: sign in with the code it carries.
  useEffect(() => {
    if (linkCode.current && lastTruck) void signInWithCode(lastTruck, linkCode.current);
  }, []);

  // While waiting: ask every 3 seconds whether the office answered.
  useEffect(() => {
    if (!waiting) return;
    let stop = false;
    const tick = async () => {
      setNow(Date.now());
      if (Date.now() > waiting.until) { finish(null, "Nobody answered in time. Ask again, or call the office."); return; }
      try {
        const answer = await api.waitSignIn(waiting.id, waiting.secret);
        if (stop) return;
        if (answer.status === "allowed") { finish(null, ""); setMyTruck(waiting.truckId); onSignedIn(); }
        else if (answer.status !== "waiting") finish(null, answer.message || "Ask again, or call the office.");
      } catch { /* no signal for a moment: keep waiting */ }
    };
    const id = window.setInterval(() => void tick(), 3000);
    const clock = window.setInterval(() => setNow(Date.now()), 1000);
    return () => { stop = true; window.clearInterval(id); window.clearInterval(clock); };
  }, [waiting]);

  function finish(next: Waiting | null, message: string) { keepWaiting(next); setWaiting(next); setError(message); }

  async function ask() {
    if (!truck.trim() || busy) return;
    setBusy(true); setError("");
    try {
      const ticket = await api.askSignIn(truck.trim());
      finish({ ...ticket, until: Date.now() + ticket.secondsLeft * 1000 }, "");
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  async function signInWithCode(t: string, c: string) {
    setBusy(true); setError("");
    try { await api.signInDriver(t.trim(), c); setMyTruck(t.trim()); onSignedIn(); }
    catch (e) { setError((e as Error).message); setWithCode(true); setCode(""); }
    setBusy(false);
  }

  if (waiting) {
    const left = Math.max(0, Math.round((waiting.until - now) / 1000));
    return (
      <div className="signin__box" role="status" aria-live="polite">
        <div>
          <h1>Waiting for the office</h1>
          <p className="muted">Truck <b>{waiting.truckId}</b>. The office sees your request and lets this phone in.</p>
        </div>
        <div className="signin__number" aria-label={`Your number is ${waiting.number}`}>{waiting.number}</div>
        <p className="muted small" style={{ textAlign: "center", margin: 0 }}>If the office calls, tell them this number. {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")} left.</p>
        <Button variant="secondary" block onClick={() => finish(null, "")}>Cancel</Button>
      </div>
    );
  }

  return (
    <form className="signin__box" onSubmit={(e: FormEvent) => { e.preventDefault(); void (withCode ? signInWithCode(truck, code) : ask()); }}>
      <div>
        <h1>Sign in</h1>
        <p className="muted">{withCode ? "Enter your truck number and the code from the office." : "Enter your truck number. The office lets your phone in."}</p>
      </div>
      <Field label="Truck number">{(id) => <TextInput id={id} autoComplete="username" autoCapitalize="characters" maxLength={40} value={truck} onChange={(e) => setTruck(e.target.value)} />}</Field>
      {withCode && <Field label="Code" hint="Eight letters and numbers, like K7MP-3QXA. A code works once, for 5 minutes.">
        {(id) => <TextInput id={id} autoComplete="one-time-code" autoCapitalize="characters" autoFocus spellCheck={false} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
      </Field>}
      {error && <Notice tone="error">{error}</Notice>}
      <Button type="submit" block large disabled={busy || !truck.trim() || (withCode && !code.trim())}>
        {busy ? "Please wait…" : withCode ? "Sign in" : "Ask the office to let me in"}
      </Button>
      <button type="button" className="sig-link small" onClick={() => { setWithCode(!withCode); setError(""); }}>
        {withCode ? "No code? Ask the office instead" : "I have a code from the office"}
      </button>
      <button type="button" className="sig-link small" onClick={onOffice}>Office staff: sign in with your account</button>
    </form>
  );
}
