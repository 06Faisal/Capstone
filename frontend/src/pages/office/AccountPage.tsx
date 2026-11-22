import { useState, type FormEvent } from "react";
import { api } from "@/api";
import { Button, Field, Notice, PageHeader, Panel, Tag, TextInput } from "@/components/ui";
import { alertsOn, setAlerts } from "@/lib/alerts";
import { useWho } from "@/lib/session";
import { ACCESS_TEXT, MIN_PASSWORD } from "./UsersPage";

/** The signed-in person's own account: who they are, their password, and signing out on every device. */
export function AccountPage() {
  const who = useWho();
  const owner = who.username === "owner";
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [alerts, setAlertsState] = useState(alertsOn);
  const [alertNote, setAlertNote] = useState("");

  async function toggleAlerts() {
    const on = !alerts;
    const allowed = await setAlerts(on);
    setAlertsState(on);
    setAlertNote(on && !allowed ? "Sound is on. The browser did not allow notifications; allow them for this site in its settings to see them in other tabs too." : "");
  }

  async function change(e: FormEvent) {
    e.preventDefault();
    setError(""); setDone("");
    if (next.length < MIN_PASSWORD) return setError(`Choose a new password of at least ${MIN_PASSWORD} characters.`);
    if (next !== again) return setError("The two new passwords are not the same.");
    setBusy(true);
    try {
      await api.changePassword(current, next);
      setCurrent(""); setNext(""); setAgain("");
      setDone("Your password is changed. Any other device signed in to your account has been signed out.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function everywhere() {
    if (!window.confirm("Sign out on every device, this one too? Use this if a laptop or phone signed in to your account was lost.")) return;
    try { await api.signOutEverywhere(); } catch (err) { return setError((err as Error).message); }
    window.location.assign("/");
  }

  return (
    <>
      <PageHeader title="Your account" subtitle="Your sign-in, and what your account may do." />
      <div className="split">
        <Panel title={who.name ?? who.username ?? "Account"} actions={who.access && <Tag tone={who.access === "viewer" ? "neutral" : "ok"}>{ACCESS_TEXT[who.access].label}</Tag>}>
          <div className="stack">
            <div><span className="muted">Username</span><div className="strong">{who.username}</div></div>
            {who.access && <p className="muted small" style={{ margin: 0 }}>{ACCESS_TEXT[who.access].text}</p>}
            <div><Button variant="secondary" onClick={() => void everywhere()}>Sign out on every device</Button></div>
            <div className="stack-sm">
              <span className="strong">Problem alerts on this computer</span>
              <span className="muted small">A sound and a notification as soon as a driver reports a problem, also when the app is in another tab.</span>
              <div><Button variant={alerts ? "secondary" : "primary"} small onClick={() => void toggleAlerts()}>{alerts ? "Turn alerts off" : "Turn alerts on"}</Button></div>
              {alertNote && <span className="small text-warn">{alertNote}</span>}
            </div>
          </div>
        </Panel>
        <Panel title="Change your password">
          {owner ? <p className="muted" style={{ margin: 0 }}>The owner's password is <b>APP_PASSWORD</b> in the server settings. Change it there; everyone signed in as the owner is then signed out.</p> : (
            <form className="stack" onSubmit={(e) => void change(e)} noValidate>
              <Field label="Current password">{(id) => <TextInput id={id} type="password" autoComplete="current-password" maxLength={200} value={current} onChange={(e) => setCurrent(e.target.value)} />}</Field>
              <Field label="New password" hint={`At least ${MIN_PASSWORD} characters. A few unrelated words are easy to remember and hard to guess.`}>{(id) => <TextInput id={id} type="password" autoComplete="new-password" maxLength={200} value={next} onChange={(e) => setNext(e.target.value)} />}</Field>
              <Field label="New password again">{(id) => <TextInput id={id} type="password" autoComplete="new-password" maxLength={200} value={again} onChange={(e) => setAgain(e.target.value)} />}</Field>
              {error && <Notice tone="error">{error}</Notice>}
              {done && <Notice tone="ok">{done}</Notice>}
              <Button type="submit" disabled={busy || !current || !next}>{busy ? "Saving…" : "Change password"}</Button>
            </form>
          )}
          {owner && error && <Notice tone="error">{error}</Notice>}
        </Panel>
      </div>
    </>
  );
}
