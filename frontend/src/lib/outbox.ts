import { useSyncExternalStore } from "react";

/**
 * The driver's changes (loading, deliveries, temperatures, problem reports), kept on the phone until the server has them.
 *
 * Drivers often lose signal. Each change is saved here first, then sent; without signal it waits and is sent again when
 * the phone is back online, oldest first. Every change carries a key of its own (Idempotency-Key), so the server never
 * makes it twice even if an earlier try did arrive, and the time it happened on the phone, so it is recorded at that time.
 */
export interface Job {
  id: string;
  truck: string;
  path: string;
  body: Record<string, unknown>;
  /** What the driver sees while it waits, e.g. "Delivery to Fresh Mart". */
  label: string;
  /** For deliveries and collections: the stop, so the stop list can treat it as done meanwhile. */
  stopId?: string;
  kind: "loading" | "delivery" | "temperature" | "problem";
}

export type Outcome<T> = { sent: true; data: T } | { sent: false };

const KEY = "coldchain-outbox";
const RETRY_MS = 20_000;
const listeners = new Set<() => void>();
let jobs: Job[] = load();
/** Changes the server refused for good (e.g. the stop was moved to another truck), to tell the driver. */
let refused: string[] = [];
let flushing: Promise<void> | null = null;

function load(): Job[] {
  try { return JSON.parse(localStorage.getItem(KEY) ?? "[]") as Job[]; } catch { return []; }
}
function save() {
  try { localStorage.setItem(KEY, JSON.stringify(jobs)); } catch { /* storage blocked: the list lasts until the page closes */ }
  snapshot = { jobs, refused };
  listeners.forEach((l) => l());
}
let snapshot = { jobs, refused };

/** The time now in India as HH:MM, the clock the server uses. */
export function nowHhmm(): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date());
}

const newId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);

type Answer = { ok: true; data: unknown } | { ok: false; retry: boolean; message: string };

async function post(job: Job): Promise<Answer> {
  let res: Response;
  try {
    res = await fetch(`/api${job.path}`, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "Idempotency-Key": job.id }, body: JSON.stringify(job.body) });
  } catch {
    return { ok: false, retry: true, message: "No signal" };
  }
  if (res.ok) return { ok: true, data: res.status === 204 ? undefined : await res.json().catch(() => undefined) };
  const detail = (await res.json().catch(() => null))?.detail;
  const message = typeof detail === "string" ? detail : "The server did not accept it.";
  // Signed out, too many requests or a server problem: try again later. Anything else will never be accepted as it is.
  return { ok: false, retry: res.status === 401 || res.status === 429 || res.status >= 500, message };
}

/** The server's answers to changes sent by `flush`, for `submit` to pick up. */
const answers = new Map<string, Answer>();

/** The truck whose driver is signed in on this phone; null for office staff, who may send for any truck. A change saved
 * for another truck (its driver signed out before there was signal) waits until that truck signs in again, because the
 * server would refuse it from this sign-in and it would be lost. */
let sender: string | null = null;
export function setOutboxSender(truck: string | null) {
  sender = truck;
  if (jobs.length) void flush();
}
const mine = (job: Job) => sender === null || job.truck.toLowerCase() === sender.toLowerCase();

/** Changes saved on this phone for a truck, still waiting to be sent. */
export const waitingFor = (truck: string) => jobs.filter((j) => j.truck.toLowerCase() === truck.toLowerCase()).length;

/** Sends what is waiting, oldest first, one at a time. Stops at the first one that cannot be sent yet, so the order is kept. */
export function flush(): Promise<void> {
  flushing ??= (async () => {
    // Wait one tick before anything else. Without it, a run with nothing to send finishes (and clears `flushing`) before
    // `flushing` is set to it, which would leave `flushing` set for good and stop every later change from being sent.
    await Promise.resolve();
    try {
      for (;;) {
        const job = jobs.find(mine);
        if (!job) break;
        const answer = await post(job);
        if (!answer.ok && answer.retry) break;
        jobs = jobs.filter((j) => j.id !== job.id);
        answers.set(job.id, answer);
        // "Already delivered" or "already loaded" means an earlier try arrived: nothing is lost.
        if (!answer.ok && !/already/i.test(answer.message)) refused = [...refused, `${job.label}: ${answer.message}`];
        save();
      }
    } finally {
      flushing = null;
    }
  })();
  return flushing;
}

/**
 * Saves a change on the phone and sends it (after any older ones). Resolves with the server's answer when it got through,
 * with { sent: false } when it is waiting for signal, and rejects only when the server refused it for good.
 */
export async function submit<T>(job: Omit<Job, "id">): Promise<Outcome<T>> {
  // The same loading or the same stop's record already waiting to be sent: not queued twice (a double tap, or going back and sending again).
  if ((job.kind === "loading" || job.kind === "delivery") && jobs.some((j) => j.kind === job.kind && j.truck === job.truck && j.stopId === job.stopId)) {
    await flush();
    return { sent: false };
  }
  const full: Job = { ...job, id: newId(), body: { ...job.body, at: job.body.at ?? nowHhmm() } };
  jobs = [...jobs, full];
  save();
  await flush();
  if (flushing) await flushing;  // a send already under way when this one was added: let it reach this change too
  if (jobs.some((j) => j.id === full.id)) await flush();
  const answer = answers.get(full.id);
  answers.delete(full.id);
  if (!answer) return { sent: false };
  if (!answer.ok) {
    refused = refused.filter((r) => !r.startsWith(`${full.label}: `));  // told to the driver right here instead
    save();
    if (/already/i.test(answer.message)) return { sent: true, data: undefined as T };
    throw new Error(answer.message);
  }
  return { sent: true, data: answer.data as T };
}

export function dismissRefused() { refused = []; save(); }

/** What is waiting to be sent, and what the server refused, for the banner and the stop list. */
export const useOutbox = () =>
  useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => snapshot);

if (typeof window !== "undefined") {
  window.addEventListener("online", () => void flush());
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") void flush(); });
  window.setInterval(() => { if (jobs.length) void flush(); }, RETRY_MS);
  window.addEventListener("storage", (e) => { if (e.key === KEY) { jobs = load(); snapshot = { jobs, refused }; listeners.forEach((l) => l()); } });
}
