import { useEffect, useRef, useState } from "react";
import { api } from "@/api";
import { announce } from "@/lib/alerts";
import { canChange, useWho } from "@/lib/session";
import { useAsync, useRefresh } from "@/lib/useAsync";
import { Button, Notice } from "./ui";

/**
 * Drivers' phones asking to be let in, shown on every office screen: the driver is waiting at the truck. Each request runs
 * out after 5 minutes. The phone shows a four-digit number; if in doubt, call the driver and ask for it.
 */
export function PhonesAsking() {
  const state = useAsync(() => api.getSignInRequests());
  useRefresh(state.reload, 5000);
  const may = canChange(useWho());
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const seen = useRef<Set<string> | null>(null);
  const asking = state.data ?? [];

  useEffect(() => {
    if (!state.data) return;
    if (seen.current) for (const r of state.data.filter((x) => !seen.current!.has(x.id))) announce(`Truck ${r.truckId}'s phone asks to sign in`, `Number ${r.number}. Allow or refuse it at the top of the screen.`);
    seen.current = new Set(state.data.map((r) => r.id));
  }, [state.data]);

  if (!asking.length) return null;
  async function decide(id: string, allow: boolean) {
    setBusy(id); setError("");
    try { await api.decideSignIn(id, allow); } catch (e) { setError((e as Error).message); }
    setBusy(""); void state.reload();
  }
  return (
    <Notice tone="warn">
      <div className="stack-sm">
        {error && <span>{error}</span>}
        {asking.map((r) => (
          <div key={r.id} className="row-action">
            <span>
              <b>Truck {r.truckId}{r.driver && r.driver !== "Not assigned" ? ` (${r.driver})` : ""}: a phone asks to sign in.</b> Its number is <b>{r.number}</b>.
              {r.othersAsking > 0
                ? <span style={{ display: "block" }}><b>{r.othersAsking + 1} phones are asking for this truck at once.</b> Call {r.driver && r.driver !== "Not assigned" ? r.driver : "the driver"} and let in only the phone whose number they read out.</span>
                : null}
              <span className="muted small" style={{ display: "block" }}>{r.device}, at {r.askedAt}. Runs out in {Math.ceil(r.secondsLeft / 60)} min. Not sure it is your driver? Call them and ask for the number.</span>
            </span>
            {may && (
              <span className="row-tight">
                <Button variant="secondary" small disabled={busy === r.id} onClick={() => void decide(r.id, false)}>Refuse</Button>
                <Button small disabled={busy === r.id} onClick={() => void decide(r.id, true)}>Let in</Button>
              </span>
            )}
          </div>
        ))}
      </div>
    </Notice>
  );
}
