import { useEffect, useRef, useState } from "react";

export type DoorPhase = "closed" | "open" | "finished";
type Saved = { phase: DoorPhase; openedAt: number; seconds: number };

/**
 * Times how long the truck doors stay open. `targetMinutes` is the limit before the timer turns amber.
 * With a `key` (the stop), the timer is kept on the phone: going back, or the screen reloading, does not start it again.
 */
export function useDoorTimer(targetMinutes: number, key?: string) {
  const store = key ? `coldchain-doors:${key}` : "";
  const saved = useRef<Saved | null>(read(store));
  const [phase, setPhase] = useState<DoorPhase>(saved.current?.phase ?? "closed");
  const [seconds, setSeconds] = useState(saved.current ? elapsed(saved.current) : 0);
  const openedAt = useRef(saved.current?.openedAt ?? 0);

  useEffect(() => {
    if (phase !== "open") return;
    const id = setInterval(() => setSeconds(Math.round((Date.now() - openedAt.current) / 1000)), 1000);
    return () => clearInterval(id);
  }, [phase]);

  function keep(next: Saved) { if (store) try { sessionStorage.setItem(store, JSON.stringify(next)); } catch { /* storage blocked */ } }

  return {
    phase, seconds, over: seconds > targetMinutes * 60, targetMinutes,
    open: () => { if (phase !== "closed") return; openedAt.current = Date.now(); setSeconds(0); setPhase("open"); keep({ phase: "open", openedAt: openedAt.current, seconds: 0 }); },
    close: () => {
      if (phase !== "open") return;
      const s = Math.round((Date.now() - openedAt.current) / 1000);
      setSeconds(s); setPhase("finished"); keep({ phase: "finished", openedAt: openedAt.current, seconds: s });
    },
  };
}

/** Forget a stop's timer and counts once its record is sent (or queued to be sent). */
export function forgetStop(key: string) {
  try { sessionStorage.removeItem(`coldchain-doors:${key}`); sessionStorage.removeItem(`coldchain-counts:${key}`); } catch { /* storage blocked */ }
}

/** Counts (or ticks) kept on the phone for a stop, so going back does not lose them. */
export function useKept<T>(key: string, initial: T): [T, (v: T) => void] {
  const name = `coldchain-counts:${key}`;
  const [value, setValue] = useState<T>(() => { try { const v = sessionStorage.getItem(name); return v ? JSON.parse(v) as T : initial; } catch { return initial; } });
  return [value, (v: T) => { setValue(v); try { sessionStorage.setItem(name, JSON.stringify(v)); } catch { /* storage blocked */ } }];
}

function read(name: string): Saved | null {
  if (!name) return null;
  try { return JSON.parse(sessionStorage.getItem(name) ?? "null") as Saved | null; } catch { return null; }
}
const elapsed = (s: Saved) => (s.phase === "open" ? Math.round((Date.now() - s.openedAt) / 1000) : s.seconds);
