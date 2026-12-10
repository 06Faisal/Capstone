import { useState } from "react";
import { api } from "@/api";
import type { Permission } from "@/api/types";
import { canChange, useWho } from "@/lib/session";
import { useAsync, useRefresh } from "@/lib/useAsync";
import { awayText } from "@/lib/format";
import { Button, Notice, Panel, Tag } from "./ui";

const DOING: Record<Permission["action"], string> = { load: "load the truck", collect: "collect the goods", deliver: "deliver" };

/** Drivers asking to load, collect or deliver where their phone does not show them at the place. The office allows or refuses. */
export function DriverRequests() {
  const state = useAsync(() => api.getPermissions());
  useRefresh(state.reload, 15_000);
  const may = canChange(useWho());
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const all = state.data ?? [];
  if (all.length === 0) return null;
  const waiting = all.filter((p) => p.status === "waiting");
  const decided = all.filter((p) => p.status !== "waiting");

  async function decide(id: string, allow: boolean) {
    setBusy(id); setError("");
    try { await api.decidePermission(id, allow); } catch (e) { setError((e as Error).message); }
    setBusy("");
    await state.reload();
  }

  return (
    <Panel title="Drivers asking to work away from the place" actions={waiting.length ? <Tag tone="warn">{waiting.length} waiting</Tag> : undefined}>
      <div className="stack-sm">
        {error && <Notice tone="error">{error}</Notice>}
        {waiting.map((p) => (
          <div key={p.id} className="row-action">
            <span>
              <b>Truck {p.truckId}</b> wants to {DOING[p.action]} at <b>{p.place}</b>
              {p.distanceM === null || p.distanceM === undefined ? " (its phone does not know where it is)" : ` from about ${awayText(p.distanceM)} away`}. Asked at {p.askedAt}.
              <span className="muted" style={{ display: "block" }}>“{p.reason}”</span>
            </span>
            {may && (
              <span className="row-tight">
                <Button variant="secondary" small disabled={busy === p.id} onClick={() => void decide(p.id, false)}>Refuse</Button>
                <Button small disabled={busy === p.id} onClick={() => void decide(p.id, true)}>Allow</Button>
              </span>
            )}
          </div>
        ))}
        {decided.length > 0 && (
          <details>
            <summary className="muted small">Decided today ({decided.length})</summary>
            <ul className="small" style={{ margin: "8px 0 0", paddingLeft: 18 }}>
              {decided.map((p) => (
                <li key={p.id}>{p.decidedAt}: {p.status === "allowed" ? "Allowed" : "Refused"} truck {p.truckId} to {DOING[p.action]} at {p.place} ({p.decidedBy}){p.used ? ", used" : ""}. “{p.reason}”</li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Panel>
  );
}
