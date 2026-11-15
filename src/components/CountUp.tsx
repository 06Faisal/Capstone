import { useEffect, useState } from "react";

/** A number that counts up from zero when the screen opens. */
export function CountUp({ value, duration = 700 }: { value: number; duration?: number }) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setShown(value); return; }
    const start = performance.now(); let frame = 0;
    const tick = (now: number) => { const t = Math.min(1, (now - start) / duration); setShown(Math.round(value * (1 - Math.pow(1 - t, 3)))); if (t < 1) frame = requestAnimationFrame(tick); };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value, duration]);
  return <>{shown}</>;
}

/** A progress bar that fills from empty when the screen opens. */
export function ProgressBar({ value, max, label }: { value: number; max: number; label: string }) {
  const [width, setWidth] = useState(0);
  useEffect(() => { const id = requestAnimationFrame(() => setWidth(max ? (value / max) * 100 : 0)); return () => cancelAnimationFrame(id); }, [value, max]);
  return <div className="bar" role="img" aria-label={label}><div style={{ width: `${width}%` }} /></div>;
}
