import { useState, type FormEvent } from "react";
import { api } from "@/api";
import { Button, Field, Notice, TextInput } from "@/components/ui";
import "./SignInPage.css";

export function SignInPage({ onSignedIn }: { onSignedIn: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true); setError("");
    try {
      await api.signIn(password);
      onSignedIn();
    } catch (err) {
      setError((err as Error).message); setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="signin">
      <form className="signin__box" onSubmit={(e) => void submit(e)}>
        <div><h1>Cold-Chain Console</h1><p className="muted">Enter the password to continue.</p></div>
        <Field label="Password">{(id) => <TextInput id={id} type="password" autoComplete="current-password" autoFocus maxLength={200} value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
        {error && <Notice tone="error">{error}</Notice>}
        <Button type="submit" block disabled={!password || busy}>{busy ? "Signing in…" : "Sign in"}</Button>
      </form>
    </div>
  );
}
