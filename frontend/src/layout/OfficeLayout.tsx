import { NavLink, Outlet, useLocation } from "react-router-dom";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { ThemeToggle } from "@/components/ThemeToggle";
import { isAdmin, signOut, useWho } from "@/lib/session";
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
  const who = useWho();
  const menu = isAdmin(who) ? [...MENU, { to: "/users", label: "Users" }] : MENU;
  // Loaded again on every screen change, so the counts follow what was just added, removed or decided.
  const counts = useAsync(async () => {
    const [orders, trucks, problems] = await Promise.all([api.getOrders(), api.getTrucks(), api.getProblems()]);
    return { "/orders": orders.filter((o) => o.due).length, "/trucks": trucks.filter((t) => t.availableToday).length, "/problems": problems.filter((p) => p.options.length > 0 && !p.chosenOptionId).length } as Record<string, number>;
  }, [pathname]);
  const c = counts.data;
  return (
    <div className="office">
      <div className="office__bar">
      <header className="office__top">
        <NavLink to="/" className="office__brand" aria-label="Cold-Chain Console, overview">coldchain<span className="text-accent">.</span></NavLink>
        <nav className="office__nav" aria-label="Main">
          {menu.map((m) => (
            <NavLink key={m.to} to={m.to} end={m.to === "/"} className={({ isActive }) => `office__link${isActive ? " active" : ""}`}>
              {m.label}
              {c && c[m.to] > 0 && (m.to === "/problems" ? <span className="office__alert">{c[m.to]}</span> : <span className="office__count">{c[m.to]}</span>)}
            </NavLink>
          ))}
        </nav>
        <div className="office__tools">
          <ThemeToggle />
          <NavLink to="/account" className={({ isActive }) => `btn btn--ghost btn--small office__user${isActive ? " active" : ""}`} title="Your account">{who.name ?? who.username ?? "Account"}</NavLink>
          <button type="button" className="btn btn--ghost btn--small" onClick={() => void signOut()}><Icon name="signout" size={16} />Sign out</button>
        </div>
      </header>
      </div>
      <main className="office__main">
        {who.access === "viewer" && <div className="notice" role="status">Your account can look at everything but change nothing. Ask an admin if you need to make changes.</div>}
        <ErrorBoundary resetKey={pathname}><Outlet /></ErrorBoundary>
      </main>
    </div>
  );
}
