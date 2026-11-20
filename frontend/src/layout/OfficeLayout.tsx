import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { ThemeToggle } from "@/components/ThemeToggle";
import { signOut } from "@/lib/session";
import { DRIVER_APP_URL } from "@/lib/sites";
import { useAsync } from "@/lib/useAsync";
import "./OfficeLayout.css";

/** The office menu, shown as pills across the top. Add a screen: add a line here and a <Route> in App.tsx. */
const MENU: { to: string; label: string }[] = [
  { to: "/", label: "Overview" },
  { to: "/orders", label: "Orders" },
  { to: "/trucks", label: "Trucks" },
  { to: "/plan", label: "Plan" },
  { to: "/live", label: "Live map" },
  { to: "/problems", label: "Problems" },
  { to: "/summary", label: "Day report" },
  { to: "/history", label: "History" },
];

export function OfficeLayout() {
  const { pathname } = useLocation();
  // Loaded again on every screen change, so the counts follow what was just added, removed or decided.
  const counts = useAsync(async () => {
    const [orders, trucks, problems] = await Promise.all([api.getOrders(), api.getTrucks(), api.getProblems()]);
    return { "/orders": orders.length, "/trucks": trucks.filter((t) => t.availableToday).length, "/problems": problems.filter((p) => p.options.length > 0 && !p.chosenOptionId).length } as Record<string, number>;
  }, [pathname]);
  const c = counts.data;
  return (
    <div className="office">
      <div className="office__bar">
      <header className="office__top">
        <NavLink to="/" className="office__brand" aria-label="Cold-Chain Console, overview">coldchain<span className="text-accent">.</span></NavLink>
        <nav className="office__nav" aria-label="Main">
          {MENU.map((m) => (
            <NavLink key={m.to} to={m.to} end={m.to === "/"} className={({ isActive }) => `office__link${isActive ? " active" : ""}`}>
              {m.label}
              {c && c[m.to] > 0 && (m.to === "/problems" ? <span className="office__alert">{c[m.to]}</span> : <span className="office__count">{c[m.to]}</span>)}
            </NavLink>
          ))}
        </nav>
        <div className="office__tools">
          <ThemeToggle />
          {DRIVER_APP_URL && <a href={DRIVER_APP_URL} target="_blank" rel="noopener" className="btn btn--ghost btn--small" title="Open the driver app, on its own site"><Icon name="phone" size={16} />Driver app</a>}
          <button type="button" className="btn btn--ghost btn--small" onClick={() => void signOut()}><Icon name="signout" size={16} />Sign out</button>
        </div>
      </header>
      </div>
      <main className="office__main"><Outlet /></main>
    </div>
  );
}
