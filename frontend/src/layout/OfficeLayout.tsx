import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "@/api";
import { Icon, type IconName } from "@/components/Icon";
import { ThemeToggle } from "@/components/ThemeToggle";
import { signOut } from "@/lib/session";
import { useAsync } from "@/lib/useAsync";
import "./OfficeLayout.css";

/** The office side menu. Add a screen: add a line here and a <Route> in App.tsx. */
const MENU: { heading?: string; items: { to: string; label: string; icon: IconName }[] }[] = [
  { items: [{ to: "/", label: "Overview", icon: "home" }] },
  { heading: "Prepare", items: [{ to: "/orders", label: "Orders", icon: "orders" }, { to: "/trucks", label: "Trucks", icon: "truck" }, { to: "/plan", label: "Plan", icon: "plan" }] },
  { heading: "During the day", items: [{ to: "/live", label: "Live map", icon: "map" }, { to: "/problems", label: "Problems", icon: "alert" }, { to: "/summary", label: "Day report", icon: "report" }] },
];

export function OfficeLayout() {
  const { pathname } = useLocation();
  // Loaded again on every screen change, so the counts in the menu follow what was just added or removed.
  const counts = useAsync(async () => {
    const [orders, trucks, problems, meta] = await Promise.all([api.getOrders(), api.getTrucks(), api.getProblems(), api.getMeta()]);
    return { "/orders": orders.length, "/trucks": trucks.filter((t) => t.availableToday).length, "/problems": problems.filter((p) => p.options.length > 0 && !p.chosenOptionId).length, depot: meta.depotName };
  }, [pathname]);
  const c = counts.data as (Record<string, number | string> | null);
  const today = new Date().toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  return (
    <div className="office">
      <aside className="office__side">
        <div className="office__brand">Cold-Chain Console</div>
        <nav className="office__nav" aria-label="Main">
          {MENU.map((group, g) => (
            <div key={g} className="office__group">
              {group.heading && <div className="office__heading">{group.heading}</div>}
              {group.items.map((m) => (
                <NavLink key={m.to} to={m.to} end={m.to === "/"} className={({ isActive }) => `office__link${isActive ? " active" : ""}`}>
                  <Icon name={m.icon} size={18} /><span className="grow">{m.label}</span>
                  {c && Number(c[m.to]) > 0 && <span className={`office__count${m.to === "/problems" ? " office__count--alert" : ""}`}>{c[m.to]}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="office__foot"><NavLink to="/driver" className="office__link"><Icon name="phone" size={18} />Driver app</NavLink></div>
      </aside>
      <div className="office__body">
        <header className="office__top">
          <span className="strong">{c?.depot ?? ""}</span>
          <span className="muted grow">{today}</span>
          <ThemeToggle />
          <button type="button" className="btn btn--ghost btn--small" onClick={() => void signOut()}><Icon name="signout" size={16} />Sign out</button>
        </header>
        <main className="office__main"><Outlet /></main>
      </div>
    </div>
  );
}
