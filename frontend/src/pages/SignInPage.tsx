import { useState, type FormEvent } from "react";
import { api } from "@/api";
import { Button, Field, Notice, TextInput } from "@/components/ui";
import { useMyTruck } from "@/lib/myTruck";
import { IS_DRIVER_APP } from "@/lib/sites";
import { DriverSignIn } from "./DriverSignIn";
import "./SignInPage.css";

/** The last username signed in with on this computer, filled in next time (never the password). */
const LAST_USER = "coldchain-last-username";

/** The office signs in with the password. On the driver site a driver signs in with their truck's number and the code
 * the office gave them, and then sees only that truck; office staff can still use the password there. */
export function SignInPage({ onSignedIn }: { onSignedIn: () => void }) {
  const lastTruck = useMyTruck();  // from the link the office sent (?truck=C-01), or the last one used on this phone
  const [asDriver, setAsDriver] = useState(IS_DRIVER_APP);
  const [truck, setTruck] = useState(lastTruck);
  const [username, setUsername] = useState(() => { try { return localStorage.getItem(LAST_USER) ?? ""; } catch { return ""; } });
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = Boolean(secret.trim() && (asDriver ? truck.trim() : username.trim()));

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true); setError("");
    try {
      await (asDriver ? api.signInDriver(truck.trim(), secret) : api.signIn(username.trim(), secret));
      if (!asDriver) { try { localStorage.setItem(LAST_USER, username.trim()); } catch { /* storage blocked */ } }
      onSignedIn();
    } catch (err) {
      setError((err as Error).message); setSecret("");
    } finally {
      setBusy(false);
    }
  }

  function switchTo(driver: boolean) {
    setAsDriver(driver); setSecret(""); setError("");
  }

  if (asDriver) return <div className="signin"><DriverSignIn onSignedIn={onSignedIn} onOffice={() => switchTo(false)} /></div>;

  return (
    <div className="signin">
      <form className="signin__box" onSubmit={(e) => void submit(e)}>
        <div>
          <h1>Cold-Chain Console</h1>
          <p className="muted">{asDriver ? "Enter your truck number and the code from the office." : "Sign in with your username and password."}</p>
        </div>
        {asDriver && <Field label="Truck number">{(id) => <TextInput id={id} autoComplete="username" autoCapitalize="characters" maxLength={40} value={truck} onChange={(e) => setTruck(e.target.value)} />}</Field>}
        {asDriver
          ? <Field label="Code" hint="Eight letters and numbers, like K7MP-3QXA.">{(id) => <TextInput id={id} autoComplete="current-password" autoCapitalize="characters" autoFocus={Boolean(truck)} spellCheck={false} maxLength={40} value={secret} onChange={(e) => setSecret(e.target.value)} />}</Field>
          : <>
            <Field label="Username" hint="Ask an admin for an account. The site's owner signs in as “owner”.">{(id) => <TextInput id={id} autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus={!username} maxLength={40} value={username} onChange={(e) => setUsername(e.target.value)} />}</Field>
            <Field label="Password">{(id) => <TextInput id={id} type="password" autoComplete="current-password" autoFocus={Boolean(username)} maxLength={200} value={secret} onChange={(e) => setSecret(e.target.value)} />}</Field>
          </>}
        {error && <Notice tone="error">{error}</Notice>}
        <Button type="submit" block disabled={!ready || busy}>{busy ? "Signing in…" : "Sign in"}</Button>
        {IS_DRIVER_APP && (
          <button type="button" className="sig-link small" onClick={() => switchTo(!asDriver)}>
            {asDriver ? "Office staff: sign in with your account" : "Driver: sign in with your truck's code"}
          </button>
        )}
      </form>
    </div>
  );
}
