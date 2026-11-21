import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, OfflineError, SIGNED_OUT } from "@/api";
import { IS_DRIVER_APP } from "@/lib/sites";
import { SignInPage } from "@/pages/SignInPage";

type State = "checking" | "in" | "out" | "unreachable";

/** Whether this device was signed in when it last reached the server. Lets the driver app open without signal; the
 * server still checks the sign-in on everything once there is signal again. */
const REMEMBER = "coldchain-signed-in";
const remember = (yes: boolean) => { try { if (yes) localStorage.setItem(REMEMBER, "1"); else localStorage.removeItem(REMEMBER); } catch { /* storage blocked */ } };
const remembered = () => { try { return localStorage.getItem(REMEMBER) === "1"; } catch { return false; } };

/** Shows the app only to someone who is signed in; otherwise the sign-in screen. */
export function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>("checking");
  const check = useCallback(() => {
    setState("checking");
    api.getSession()
      .then((s) => { remember(s.signedIn); setState(s.signedIn ? "in" : "out"); })
      .catch((e) => setState(IS_DRIVER_APP && e instanceof OfflineError && remembered() ? "in" : "unreachable"));
  }, []);
  useEffect(check, [check]);
  // Any screen that gets "please sign in" from the server sends this, for example when the session has run out.
  useEffect(() => {
    const out = () => { remember(false); setState("out"); };
    window.addEventListener(SIGNED_OUT, out);
    return () => window.removeEventListener(SIGNED_OUT, out);
  }, []);

  if (state === "in") return <>{children}</>;
  if (state === "out") return <SignInPage onSignedIn={() => { remember(true); setState("in"); }} />;
  return (
    <div className="signin">
      {state === "checking"
        ? <p className="muted">Loading…</p>
        : <div className="stack-sm" style={{ textAlign: "center" }}><p>The server cannot be reached.</p><button type="button" className="btn btn--secondary" onClick={check}>Try again</button></div>}
    </div>
  );
}

export async function signOut() {
  await api.signOut().catch(() => undefined);
  window.dispatchEvent(new Event(SIGNED_OUT));
}
