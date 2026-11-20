import { useTheme } from "@/lib/theme";

/** Light or dark, as two pills side by side. */
export function ThemeToggle() {
  const [theme, setTheme] = useTheme();
  return (
    <div className="seg" role="group" aria-label="Appearance">
      <button type="button" aria-pressed={theme === "light"} onClick={() => setTheme("light")}>Light</button>
      <button type="button" aria-pressed={theme === "dark"} onClick={() => setTheme("dark")}>Dark</button>
    </div>
  );
}
