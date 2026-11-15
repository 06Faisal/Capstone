import { useEffect, useState } from "react";

/** The colour templates. Each one is a block in src/theme/tokens.css. `swatch` is the dot shown in the picker. */
export const THEMES = [
  { id: "glacier", name: "Glacier", swatch: "#0b5d78" },
  { id: "frost", name: "Frost", swatch: "#2452b3" },
  { id: "aurora", name: "Aurora", swatch: "#0a6b5e" },
  { id: "polar", name: "Polar night", swatch: "#0b1a22" },
] as const;
export type ThemeId = (typeof THEMES)[number]["id"];

const KEY = "coldchain-theme";
const isTheme = (v: string | null): v is ThemeId => THEMES.some((t) => t.id === v);

/** Reads the template from the address (?theme=frost), then from the last choice, else Glacier. */
export function initialTheme(): ThemeId {
  const fromUrl = new URLSearchParams(window.location.search).get("theme");
  if (isTheme(fromUrl)) return fromUrl;
  try { const saved = localStorage.getItem(KEY); if (isTheme(saved)) return saved; } catch { /* storage unavailable */ }
  return "glacier";
}
export function applyTheme(id: ThemeId) {
  document.documentElement.dataset.theme = id;
  try { localStorage.setItem(KEY, id); } catch { /* storage unavailable */ }
}

export function useTheme() {
  const [theme, setTheme] = useState<ThemeId>(() => (document.documentElement.dataset.theme as ThemeId) || "glacier");
  useEffect(() => applyTheme(theme), [theme]);
  return [theme, setTheme] as const;
}
