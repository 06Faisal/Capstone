import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "@/api";
import { Icon, type IconName } from "@/components/Icon";
import { ThemePicker } from "@/components/ThemePicker";
import { Badge } from "@/components/ui";
import { useAsync } from "@/lib/useAsync";
import "./OfficeLayout.css";

/** The office side menu. Add a screen: add a line here and a <Route> in App.tsx. */
const MENU: { to: string; label: string; icon: IconName; group: number }[] = [
  { to: "/", label: "Home", icon: "home", group: 0 },
  { to: "/orders", label: "Orders", icon: "orders", group: 1 },
  { to: "/trucks", label: "Trucks", icon: "truck", group: 1 },
  { to: "/plan", label: "Today's plan", icon: "plan", group: 1 },
  { to: "/live", label: "On the road", icon: "map", group: 1 },
  { to: "/problems", label: "Problems", icon: "alert", group: 2 },
  { to: "/summary", label: "End of day", icon: "report", group: 2 },
];

export function OfficeLayout() {
  const counts = useAsync(async () => {
    const [orders, trucks, problems, plan] = await Promise.all([api.getOrders(), api.getTrucks(), api.getProblems(), api.getPlan()]);
    return { "/orders": orders.length, "/trucks": trucks.filter((t) => t.availableToday).length, "/problems": problems.filter((p) => !p.chosenOptionId).length, depot: plan.depotName, date: plan.date };
  });
  const { pathname } = useLocation();
  const c = counts.data as (Record<string, number | string> | null);
  return (
    <div className="office">
      <aside className="office__side">
        <div className="office__brand"><span className="office__logo"><Icon name="truck" /></span><span>Cold-Chain<br />Console</span></div>
        <nav className="office__nav" aria-label="Main">
          {MENU.map((m, i) => (
            <div key={m.to}>
              {i > 0 && MENU[i - 1].group !== m.group && <div className="office__rule" />}
              <NavLink to={m.to} end={m.to === "/"} className={({ isActive }) => `office__link${isActive ? " active" : ""}`}>
                <Icon name={m.icon} /><span>{m.label}</span>
                {c && Number(c[m.to]) > 0 && <span className={`office__count${m.to === "/problems" ? " office__count--warn" : ""}`}>{c[m.to]}</span>}
              </NavLink>
            </div>
          ))}
        </nav>
        <div style={{ flexGrow: 1, minHeight: 12 }} />
        <NavLink to="/driver" className="office__link"><Icon name="phone" />Open driver app</NavLink>
      </aside>
      <div className="office__body">
        <div className="office__top">
          <span className="strong">{c?.depot ?? ""}</span>
          <span className="muted grow">{c?.date ?? ""}</span>
          {import.meta.env.VITE_API !== "http" && <Badge>Sample data</Badge>}
          <ThemePicker />
          <span className="row"><span className="office__avatar">DP</span>Dispatcher</span>
        </div>
        <main key={pathname} className="office__main enter"><Outlet /></main>
      </div>
    </div>
  );
}
