import { NavLink, Outlet, useLocation } from "react-router-dom";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { ThemeToggle } from "@/components/ThemeToggle";
import { isAdmin, signOut, useWho } from "@/lib/session";
import { useEffect, useRef } from "react";
import { announce } from "@/lib/alerts";
import { PhonesAsking } from "@/components/PhonesAsking";
import { useAsync, useRefresh } from "@/lib/useAsync";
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
  const admin = isAdmin(who);
  // Loaded again on every screen change and every 20 seconds, so the counts follow what was just added or decided
  // here and what drivers report meanwhile.
  const counts = useAsync(async () => {
    const [orders, trucks, problems, requests, signIns] = await Promise.all([api.getOrders(), api.getTrucks(), api.getProblems(), api.getPermissions(), admin ? api.getSignInAlert() : Promise.resolve(null)]);
    const open = problems.filter((p) => p.options.length > 0 && !p.chosenOptionId);
    const asking = requests.filter((p) => p.status === "waiting");
    return { counts: { "/orders": orders.filter((o) => o.due).length, "/trucks": trucks.filter((t) => t.availableToday).length, "/problems": open.length + asking.length } as Record<string, number>, open, asking, signIns };
  }, [pathname, admin]);
  useRefresh(counts.reload, 20_000);
  const c = counts.data?.counts;
  // A problem not seen before on this computer: a sound and a notification, if alerts are on (Your account).
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    const open = counts.data?.open;
    if (!open) return;
    if (seen.current) {
      for (const p of open.filter((x) => !seen.current!.has(x.id))) announce(`Truck ${p.truckId}: ${p.title}`, "A driver reported a problem. Open Problems to choose what to do.");
    }
    seen.current = new Set(open.map((p) => p.id));
  }, [counts.data]);
  // The same for a driver asking to load or deliver away from the place: they wait at the truck for the answer.
  const seenAsks = useRef<Set<string> | null>(null);
  useEffect(() => {
    const asking = counts.data?.asking;
    if (!asking) return;
    if (seenAsks.current) {
      for (const p of asking.filter((x) => !seenAsks.current!.has(x.id))) announce(`Truck ${p.truckId} asks to ${p.action} at ${p.place}`, `Not at the place: “${p.reason}”. Open Problems to allow or refuse.`);
    }
    seenAsks.current = new Set(asking.map((p) => p.id));
  }, [counts.data]);
  const signIns = counts.data?.signIns;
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
        {signIns?.alert && (
          <div className="notice notice--warn" role="alert">
            <b>{signIns.refused} refused sign-ins in the last 24 hours.</b> Someone may be guessing passwords. Check who and from where in the <NavLink to="/users">activity log</NavLink>; switch off any account that looks misused.
          </div>
        )}
        {who.access === "viewer" && <div className="notice" role="status">Your account can look at everything but change nothing. Ask an admin if you need to make changes.</div>}
        <PhonesAsking />
        <ErrorBoundary resetKey={pathname}><Outlet /></ErrorBoundary>
      </main>
    </div>
  );
}
