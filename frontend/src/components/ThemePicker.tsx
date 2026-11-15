import { THEMES, useTheme } from "@/lib/theme";

/** Four dots that switch the colour template for the whole app. */
export function ThemePicker() {
  const [theme, setTheme] = useTheme();
  return (
    <div className="theme-picker" role="group" aria-label="Colour template">
      {THEMES.map((t) => <button key={t.id} type="button" title={t.name} aria-label={t.name} aria-pressed={t.id === theme} style={{ background: t.swatch }} onClick={() => setTheme(t.id)} />)}
    </div>
  );
}
