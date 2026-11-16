import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, SIGNED_OUT } from "@/api";
import { SignInPage } from "@/pages/SignInPage";

type State = "checking" | "in" | "out" | "unreachable";

/** Shows the app only to someone who is signed in; otherwise the sign-in screen. */
export function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>("checking");
  const check = useCallback(() => {
    setState("checking");
    api.getSession().then((s) => setState(s.signedIn ? "in" : "out")).catch(() => setState("unreachable"));
  }, []);
  useEffect(check, [check]);
  // Any screen that gets "please sign in" from the server sends this, for example when the session has run out.
  useEffect(() => {
    const out = () => setState("out");
    window.addEventListener(SIGNED_OUT, out);
    return () => window.removeEventListener(SIGNED_OUT, out);
  }, []);

  if (state === "in") return <>{children}</>;
  if (state === "out") return <SignInPage onSignedIn={() => setState("in")} />;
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
