import type { Route } from "@/api/types";
import { clock } from "@/lib/format";
import type { useDoorTimer } from "@/lib/useDoorTimer";

/** How much freshness the goods for later stops have lost after `minutes` of open doors (from the route's door effect). */
export function doorLoss(effect: Route["doorEffect"] | undefined, minutes: number): { pct: number; product: string } | null {
  if (!effect?.length || minutes <= 0) return null;
  const pts = [{ minutes: 0, lostPct: 0, product: "" }, ...effect];
  for (let i = 1; i < pts.length; i++) {
    if (minutes <= pts[i].minutes) {
      const a = pts[i - 1], b = pts[i];
      return { pct: a.lostPct + ((b.lostPct - a.lostPct) * (minutes - a.minutes)) / (b.minutes - a.minutes), product: b.product };
    }
  }
  const last = pts[pts.length - 1];
  return { pct: last.lostPct * (minutes / last.minutes), product: last.product };  // beyond an hour: at least this much
}

/** The big door-open clock on the driver's loading and unloading screens. */
export function DoorTimer({ timer, effect }: { timer: ReturnType<typeof useDoorTimer>; effect?: Route["doorEffect"] }) {
  const { phase, seconds, over, targetMinutes } = timer;
  const loss = phase === "closed" ? null : doorLoss(effect, seconds / 60);
  const look = phase === "closed" ? "" : over ? " door--over" : " door--open";
  const label = phase === "closed" ? "Doors closed" : phase === "open" ? (over ? `Doors open, over ${targetMinutes} min` : "Doors open") : over ? "Doors were open too long" : "Doors closed again";
  const hint = phase === "closed" ? "Press the button when you open the doors." : over ? "The cargo is warming. Close the doors as soon as you can." : `Try to close within ${targetMinutes} minutes.`;
  return (
    <section aria-label="Door timer" role="timer" className={`door${look}`}>
      <div className="door__clock">{clock(seconds)}</div>
      <div>
        <div className="strong">{label}</div><div className="muted small">{hint}</div>
        {loss && loss.pct >= 0.01 && <div className="small" style={{ marginTop: 4 }}>
          Goods for your next stops: about {loss.pct < 0.1 ? loss.pct.toFixed(2) : loss.pct.toFixed(1)}% freshness lost so far{loss.pct >= 0.1 ? ` (most: ${loss.product})` : ""}.
        </div>}
      </div>
    </section>
  );
}
