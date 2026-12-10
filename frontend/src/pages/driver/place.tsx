import { useEffect, useState } from "react";
import { api } from "@/api";
import type { LatLng, Permission, Route } from "@/api/types";
import { Button, Field, Notice } from "@/components/ui";
import { currentFix, distanceM, useFix } from "@/lib/gps";
import { awayText } from "@/lib/format";

/** The stop id a request to load at the depot uses (as the server). */
export const LOADING = "loading";
const SLACK_M = 250;   // the phone's own GPS uncertainty counted, up to this (as backend config.GPS_SLACK_M)
const VAGUE_M = 1000;  // a position less exact than this counts as not known (as backend config.GPS_VAGUE_M)

export type Place = {
  /** The phone is at the place, the check is off, or the office allowed working away from it. */
  ok: boolean;
  /** Metres from the place, when the phone knows where it is. */
  away: number | null;
  /** This stop's newest request to the office, if any. */
  request: Permission | null;
};

/** Whether the driver may load, collect or deliver here: within the route's distance of the place (as the server checks). */
export function usePlace(route: Route | null | undefined, stopId: string, target: LatLng | null | undefined): Place {
  const fix = useFix(route?.truckId ?? "");
  const request = route?.permissions?.find((p) => p.stopId === stopId && !p.used) ?? null;
  if (!route || !target) return { ok: true, away: null, request };
  const within = route.arriveWithinM ?? 0;
  const known = fix && Date.now() - fix.at < 2 * 60_000 && fix.accuracyM <= VAGUE_M ? fix : null;
  const away = known ? distanceM(known, { lat: target[0], lng: target[1] }) : null;
  const here = within <= 0 || (away !== null && known !== null && away <= within + Math.min(known.accuracyM, SLACK_M));
  return { ok: here || request?.status === "allowed", away, request };
}


/**
 * Shown instead of "Doors opened" while the phone is not at the place: how far away it is, and a way to ask the office
 * to allow it anyway (GPS wrong, the shop's place on the map is off, goods handed over down the road...).
 */
export function NotHere({ truck, stopId, name, place, reload }: { truck: string; stopId: string; name: string; place: Place; reload: () => unknown }) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const waiting = place.request?.status === "waiting";
  useEffect(() => {  // while waiting, the office's answer reaches the phone by itself
    if (!waiting) return;
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void reload(); }, 15_000);
    return () => window.clearInterval(timer);
  }, [waiting, reload]);

  async function ask() {
    if (reason.trim().length < 3) return setError("Write a few words: why can this not be done at the place?");
    setBusy(true); setError("");
    try { await api.askPermission(truck, stopId, reason.trim(), currentFix()); setAsking(false); setReason(""); await reload(); }
    catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  const where = place.away === null ? "Your phone does not know where it is yet. Switch on location, or wait a moment for GPS."
    : `You are about ${awayText(place.away)} from ${name}. This opens when you arrive.`;
  if (waiting) {
    return <div className="stack-sm"><Notice tone="warn"><b>Asked the office at {place.request!.askedAt}.</b> Waiting for their answer; this screen updates by itself.</Notice></div>;
  }
  if (!asking) {
    return (
      <div className="stack-sm">
        {place.request?.status === "refused" && <Notice tone="error"><b>The office did not allow it</b> ({place.request.decidedBy}, {place.request.decidedAt}). Go to {name}, or call the office.</Notice>}
        <div className="muted small" style={{ textAlign: "center" }}>{where}</div>
        <Button block large variant="secondary" onClick={() => setAsking(true)}>Ask the office to allow it here</Button>
      </div>
    );
  }
  return (
    <div className="stack-sm">
      <Field label="Why can it not be done at the place?" hint="The office reads this before allowing it.">
        {(id) => <textarea id={id} className="input" rows={2} maxLength={300} placeholder="The shop's gate is on the next road" value={reason} onChange={(e) => { setReason(e.target.value); setError(""); }} />}
      </Field>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="grid-2">
        <Button variant="secondary" large disabled={busy} onClick={() => setAsking(false)}>Go back</Button>
        <Button large disabled={busy} onClick={() => void ask()}>{busy ? "Sending…" : "Send to the office"}</Button>
      </div>
    </div>
  );
}

/** A line saying the office allowed working away from the place. */
export function AllowedNote({ place }: { place: Place }) {
  if (place.request?.status !== "allowed") return null;
  return <Notice tone="ok"><b>The office allowed this here</b> ({place.request.decidedBy}, {place.request.decidedAt}).</Notice>;
}
