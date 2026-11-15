import { useEffect, useRef, useState } from "react";

export type DoorPhase = "closed" | "open" | "finished";

/** Times how long the truck doors stay open. `targetMinutes` is the limit before the timer turns amber. */
export function useDoorTimer(targetMinutes: number) {
  const [phase, setPhase] = useState<DoorPhase>("closed");
  const [seconds, setSeconds] = useState(0);
  const openedAt = useRef(0);

  useEffect(() => {
    if (phase !== "open") return;
    const id = setInterval(() => setSeconds(Math.round((Date.now() - openedAt.current) / 1000)), 1000);
    return () => clearInterval(id);
  }, [phase]);

  return {
    phase, seconds, over: seconds > targetMinutes * 60, targetMinutes,
    open: () => { openedAt.current = Date.now(); setSeconds(0); setPhase("open"); },
    close: () => { setSeconds(Math.round((Date.now() - openedAt.current) / 1000)); setPhase("finished"); },
  };
}
