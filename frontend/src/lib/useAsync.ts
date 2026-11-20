import { useCallback, useEffect, useState } from "react";

/** Loads data for a screen and gives back { data, loading, error, reload }. */
export function useAsync<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, deps);
  const reload = useCallback(() => {
    setLoading(true);
    return run().then((d) => { setData(d); setError(null); }).catch((e: Error) => setError(e.message)).finally(() => setLoading(false));
  }, [run]);
  useEffect(() => { void reload(); }, [reload]);
  return { data, error, loading, reload };
}

/** Loads again every `ms` while the screen is open and visible, so it shows what drivers and the office do elsewhere. */
export function useRefresh(reload: () => unknown, ms: number) {
  useEffect(() => {
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void reload(); }, ms);
    return () => window.clearInterval(timer);
  }, [reload, ms]);
}
