import { useEffect, useState } from "react";

/** Light or dark. Follows the device until the user picks one; the choice is remembered on this device. */
export type Theme = "light" | "dark";

const KEY = "coldchain-theme";
const isTheme = (v: string | null): v is Theme => v === "light" || v === "dark";
const deviceTheme = (): Theme => (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");

function saved(): Theme | null {
  try { const v = localStorage.getItem(KEY); return isTheme(v) ? v : null; } catch { return null; }
}
export const initialTheme = (): Theme => saved() ?? deviceTheme();

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme as Theme) || initialTheme());
  useEffect(() => applyTheme(theme), [theme]);
  // Until a choice is saved, keep following the device when it switches (for example at sunset).
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const follow = () => { if (!saved()) setTheme(deviceTheme()); };
    media.addEventListener("change", follow);
    return () => media.removeEventListener("change", follow);
  }, []);
  const choose = (next: Theme) => {
    try { localStorage.setItem(KEY, next); } catch { /* storage can be blocked; the choice then lasts until the page reloads */ }
    setTheme(next);
  };
  return [theme, choose] as const;
}
