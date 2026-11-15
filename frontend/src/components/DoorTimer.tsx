import { clock } from "@/lib/format";
import type { useDoorTimer } from "@/lib/useDoorTimer";

/** The big door-open clock on the driver's loading and unloading screens. */
export function DoorTimer({ timer }: { timer: ReturnType<typeof useDoorTimer> }) {
  const { phase, seconds, over, targetMinutes } = timer;
  const look = phase === "closed" ? "" : over ? " door--over" : " door--open";
  const label = phase === "closed" ? "Doors closed" : phase === "open" ? (over ? `Doors open · over ${targetMinutes} min` : "Doors open") : over ? "Doors were open too long" : "Doors closed again";
  const hint = phase === "closed" ? "Tap the button when you open the doors." : over ? "The cargo is warming. Close the doors as soon as you can." : `Try to close within ${targetMinutes} minutes.`;
  return (
    <section aria-label="Door timer" aria-live="polite" className={`door${look}`}>
      <div className="door__clock">{clock(seconds)}</div>
      <div><div className="strong">{label}</div><div className="door__hint">{hint}</div></div>
    </section>
  );
}
