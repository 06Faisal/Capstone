import { useCallback, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, OfflineError, SIGNED_OUT, type Access, type Session } from "@/api";
import { setMyTruck } from "@/lib/myTruck";
import { setOutboxSender, waitingFor } from "@/lib/outbox";
import { IS_DRIVER_APP } from "@/lib/sites";
import { SignInPage } from "@/pages/SignInPage";

type State = "checking" | "in" | "out" | "unreachable";

/** Who is signed in on this device: an office account (what it may do depends on `access`) or one truck's driver (only that truck). */
export type Who = { role: "office" | "driver"; truckId: string | null; username?: string | null; name?: string | null; access?: Access | null };
const OFFICE: Who = { role: "office", truckId: null, username: "owner", name: "Owner", access: "admin" };

/** Who was signed in when this device last reached the server. Lets the driver app open without signal; the server
 * still checks the sign-in on everything once there is signal again. */
const REMEMBER = "coldchain-signed-in";
function remember(who: Who | null) {
  try { if (who) localStorage.setItem(REMEMBER, JSON.stringify(who)); else localStorage.removeItem(REMEMBER); } catch { /* storage blocked */ }
}
function remembered(): Who | null {
  try {
    const saved = localStorage.getItem(REMEMBER);
    if (!saved) return null;
    if (saved === "1") return OFFICE;  // saved by the version before drivers had their own sign-in
    const who = JSON.parse(saved) as Who;
    return who.role === "driver" && typeof who.truckId === "string" ? who : who.role === "office" ? { ...OFFICE, ...who } : null;
  } catch { return null; }
}

let current: Who = OFFICE;
const listeners = new Set<() => void>();
function setWho(who: Who) {
  current = who;
  if (who.role === "driver" && who.truckId) setMyTruck(who.truckId);  // a driver's phone is for their truck only
  setOutboxSender(who.role === "driver" ? who.truckId : null);
  listeners.forEach((l) => l());
}
/** Who is signed in. Inside SessionGate, so always known. */
export const useWho = () => useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => current);

const whoFrom = (s: Session): Who => (s.role === "driver" && s.truckId ? { role: "driver", truckId: s.truckId }
  : { role: "office", truckId: null, username: s.username ?? "owner", name: s.name ?? s.username ?? "Owner", access: s.access ?? "admin" });

/** What the signed-in office account may do. */
export const canChange = (who: Who) => who.role === "driver" || who.access !== "viewer";
export const isAdmin = (who: Who) => who.role === "office" && who.access === "admin";

/** Shows the app only to someone who is signed in; otherwise the sign-in screen. */
export function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>("checking");
  const check = useCallback(() => {
    setState("checking");
    api.getSession()
      .then((s) => {
        const who = s.signedIn ? whoFrom(s) : null;
        remember(who);
        if (who) setWho(who);
        setState(who ? "in" : "out");
      })
      .catch((e) => {
        const saved = remembered();
        if (IS_DRIVER_APP && e instanceof OfflineError && saved) { setWho(saved); setState("in"); } else setState("unreachable");
      });
  }, []);
  useEffect(check, [check]);
  // Any screen that gets "please sign in" from the server sends this, for example when the session has run out.
  useEffect(() => {
    const out = () => { remember(null); setState("out"); };
    window.addEventListener(SIGNED_OUT, out);
    return () => window.removeEventListener(SIGNED_OUT, out);
  }, []);

  if (state === "in") return <>{children}</>;
  if (state === "out") return <SignInPage onSignedIn={check} />;
  return (
    <div className="signin">
      {state === "checking"
        ? <p className="muted">Loading…</p>
        : <div className="stack-sm" style={{ textAlign: "center" }}><p>The server cannot be reached.</p><button type="button" className="btn btn--secondary" onClick={check}>Try again</button></div>}
    </div>
  );
}

export async function signOut() {
  // A driver's changes still waiting for signal stay on the phone and are sent when this truck signs in again.
  const waiting = current.role === "driver" && current.truckId ? waitingFor(current.truckId) : 0;
  if (waiting && !window.confirm(`${waiting} ${waiting === 1 ? "change is" : "changes are"} still waiting for signal. They stay on this phone and are sent when truck ${current.truckId} signs in here again. Sign out anyway?`)) return;
  await api.signOut().catch(() => undefined);
  window.dispatchEvent(new Event(SIGNED_OUT));
}
