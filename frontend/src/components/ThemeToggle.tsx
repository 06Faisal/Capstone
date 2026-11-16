import { useTheme } from "@/lib/theme";
import { Icon } from "./Icon";

/** Switches between the light and the dark scheme. */
export function ThemeToggle() {
  const [theme, setTheme] = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" className="btn btn--ghost btn--small" onClick={() => setTheme(next)} aria-label={`Switch to ${next} mode`}>
      <Icon name={theme === "dark" ? "sun" : "moon"} size={16} />{theme === "dark" ? "Light" : "Dark"}
    </button>
  );
}
