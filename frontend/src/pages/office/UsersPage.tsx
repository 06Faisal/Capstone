import { useMemo, useState, type FormEvent } from "react";
import { api } from "@/api";
import type { Access, AuditEntry, User } from "@/api/types";
import { AsyncView, Button, Field, Notice, PageHeader, Pager, Panel, Select, Tag, TextInput } from "@/components/ui";
import { useWho } from "@/lib/session";
import { useAsync } from "@/lib/useAsync";
import { usePage } from "@/lib/usePage";

/** The same rules the server applies (backend/app/models.py). */
export const MIN_PASSWORD = 12;
const USERNAME = /^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$/;

export const ACCESS_TEXT: Record<Access, { label: string; text: string }> = {
  admin: { label: "Admin", text: "Everything, including people's accounts and the activity log." },
  dispatcher: { label: "Dispatcher", text: "The day's work: orders, trucks, the plan, problems and drivers' codes. Not accounts." },
  viewer: { label: "Viewer", text: "May look at every screen but change nothing." },
};
const ACCESS: Access[] = ["dispatcher", "viewer", "admin"];
const EMPTY = { username: "", name: "", access: "dispatcher" as Access, password: "" };

const when = (iso: string | null | undefined) => {
  if (!iso) return "Never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
};

/** A first password for a new account, or a new one for someone who forgot theirs: easy to read out, hard to guess. */
function suggestPassword(): string {
  const letters = "abcdefghjkmnpqrstuvwxyz23456789";
  const pick = new Uint32Array(16);
  crypto.getRandomValues(pick);
  const s = Array.from(pick, (n) => letters[n % letters.length]).join("");
  return `${s.slice(0, 4)}-${s.slice(4, 8)}-${s.slice(8, 12)}-${s.slice(12)}`;
}

export function UsersPage() {
  const me = useWho();
  const state = useAsync(async () => { const [users, audit] = await Promise.all([api.getUsers(), api.getAudit()]); return { users, audit }; });
  const [draft, setDraft] = useState(EMPTY);
  const [error, setError] = useState("");
  const [told, setTold] = useState("");
  const [busy, setBusy] = useState(false);

  async function change(action: () => Promise<unknown>, success = "") {
    setError(""); setTold("");
    try { await action(); setTold(success); } catch (e) { setError((e as Error).message); }
    await state.reload();
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    setError(""); setTold("");
    if (!USERNAME.test(draft.username.trim())) return setError("Choose a username of 3 to 32 letters, digits, dots, dashes or underscores, for example priya.k");
    if (!draft.name.trim()) return setError("Enter the person's name.");
    if (draft.password.length < MIN_PASSWORD) return setError(`Their first password needs at least ${MIN_PASSWORD} characters. Press Suggest for one.`);
    setBusy(true);
    try {
      const user = await api.addUser({ username: draft.username.trim(), name: draft.name.trim(), access: draft.access, password: draft.password });
      setTold(`Account ${user.username} added. Give ${user.name} the username and the first password; they can change the password under Account.`);
      setDraft(EMPTY);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
    await state.reload();
  }

  const reset = (u: User) => {
    const password = suggestPassword();
    if (!window.confirm(`Set a new password for ${u.name}? Every device signed in to their account is signed out.`)) return;
    void change(() => api.resetPassword(u.username, password), `New password for ${u.username}: ${password}\nGive it to ${u.name} now; it is not shown again.`);
  };
  const remove = (u: User) => { if (window.confirm(`Remove ${u.name}'s account (${u.username})? They are signed out and can no longer sign in.`)) void change(() => api.removeUser(u.username)); };

  return (
    <AsyncView state={state}>{({ users, audit }) => (
      <>
        <PageHeader title="Users" subtitle="Everyone in the office has their own sign-in. What they may do depends on their access; every change is in the activity log under their name." />
        {error && <Notice tone="error">{error}</Notice>}
        {told && <Notice tone="ok"><span className="pre-wrap">{told}</span></Notice>}
        <div className="split">
          <Panel title={`${users.length} ${users.length === 1 ? "account" : "accounts"}`} flush>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Person</th><th>Access</th><th>Last sign-in</th><th /></tr></thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.username}>
                      <td><div className="row-tight"><span className="strong">{u.name}</span>{u.disabled && <Tag tone="warn">Switched off</Tag>}{u.username === me.username && <Tag>You</Tag>}</div><div className="muted small">{u.username}</div></td>
                      <td>{u.owner ? <span>Admin <span className="muted small">(site owner)</span></span> : (
                        <Select aria-label={`Access for ${u.username}`} value={u.access} disabled={u.username === me.username}
                          onChange={(e) => void change(() => api.changeUser(u.username, { name: u.name, access: e.target.value as Access, disabled: u.disabled }))}>
                          {ACCESS.map((a) => <option key={a} value={a}>{ACCESS_TEXT[a].label}</option>)}
                        </Select>
                      )}</td>
                      <td className="nowrap small">{u.owner ? <span className="muted">Set by APP_PASSWORD</span> : when(u.lastSignIn)}</td>
                      <td className="right nowrap">{!u.owner && u.username !== me.username && (
                        <>
                          <Button variant="secondary" small onClick={() => reset(u)}>New password</Button>{" "}
                          <Button variant="ghost" small onClick={() => void change(() => api.changeUser(u.username, { name: u.name, access: u.access, disabled: !u.disabled }))}>{u.disabled ? "Switch on" : "Switch off"}</Button>{" "}
                          <Button variant="ghost" small onClick={() => remove(u)}>Remove</Button>
                        </>
                      )}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
          <Panel title="Add an account">
            <form className="stack" onSubmit={(e) => void add(e)} noValidate>
              <Field label="Name">{(id) => <TextInput id={id} maxLength={80} placeholder="Priya Kumar" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />}</Field>
              <Field label="Username" hint="What they type to sign in. Letters, digits, dots, dashes or underscores.">{(id) => <TextInput id={id} maxLength={32} autoCapitalize="none" spellCheck={false} placeholder="priya.k" value={draft.username} onChange={(e) => setDraft({ ...draft, username: e.target.value })} />}</Field>
              <Field label="Access" hint={ACCESS_TEXT[draft.access].text}>{(id) => <Select id={id} value={draft.access} onChange={(e) => setDraft({ ...draft, access: e.target.value as Access })}>{ACCESS.map((a) => <option key={a} value={a}>{ACCESS_TEXT[a].label}</option>)}</Select>}</Field>
              <Field label="First password" hint={`At least ${MIN_PASSWORD} characters. They change it after signing in.`}>{(id) => (
                <div className="row-tight"><TextInput id={id} className="grow" maxLength={200} autoComplete="off" spellCheck={false} value={draft.password} onChange={(e) => setDraft({ ...draft, password: e.target.value })} />
                  <Button variant="secondary" small onClick={() => setDraft({ ...draft, password: suggestPassword() })}>Suggest</Button></div>
              )}</Field>
              <Button type="submit" disabled={busy}>{busy ? "Adding…" : "Add account"}</Button>
            </form>
          </Panel>
        </div>
        <ActivityLog entries={audit} />
      </>
    )}</AsyncView>
  );
}

/** Who changed what and when, newest first, searchable, a page at a time. */
function ActivityLog({ entries }: { entries: AuditEntry[] }) {
  const [query, setQuery] = useState("");
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? entries.filter((e) => `${e.actorName} ${e.actor} ${e.action} ${e.detail}`.toLowerCase().includes(q)) : entries;
  }, [entries, query]);
  const { rows, pager } = usePage(shown, 15);
  return (
    <Panel title="Activity log" actions={<TextInput aria-label="Search the activity log" placeholder="Search by person, action or detail" value={query} onChange={(e) => setQuery(e.target.value)} style={{ maxWidth: 280 }} />} flush>
      {shown.length === 0 ? <p className="empty">{entries.length ? "Nothing matches that search." : "Nothing has been recorded yet."}</p> : (
        <>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>When</th><th>Who</th><th>What</th></tr></thead>
              <tbody>
                {rows.map((e, i) => (
                  <tr key={`${e.time}-${i}`}>
                    <td className="nowrap small">{when(e.time)}</td>
                    <td><div className="strong">{e.actorName}</div>{e.address && <div className="muted small">{e.address}</div>}</td>
                    <td><div className={e.action.startsWith("Refused") ? "text-warn strong" : "strong"}>{e.action}</div>{e.detail && <div className="muted small">{e.detail}</div>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager {...pager} noun="entries" />
        </>
      )}
    </Panel>
  );
}
