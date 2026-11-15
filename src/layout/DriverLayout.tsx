import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { Icon, type IconName } from "@/components/Icon";
import { Badge } from "@/components/ui";
import { temperature } from "@/lib/format";
import "./DriverLayout.css";

/** The truck this phone belongs to. In the real app this comes from the driver's login. */
export const MY_TRUCK = "C-02";

const TABS: { to: string; label: string; icon: IconName }[] = [
  { to: "/driver", label: "Stops", icon: "plan" },
  { to: "/driver/map", label: "Map", icon: "map" },
  { to: "/driver/truck", label: "Truck", icon: "truck" },
  { to: "/driver/help", label: "Help", icon: "alert" },
];

interface Props {
  title: string;
  subtitle?: string;
  /** Cargo temperature chip in the top bar. */
  cargo?: { temp: number; warm: boolean };
  /** Buttons pinned above the tab bar, within thumb reach. */
  action?: ReactNode;
  flush?: boolean;
  children: ReactNode;
}

/** The frame around every driver screen: top bar, content, pinned action, bottom tabs. */
export function DriverScreen({ title, subtitle, cargo, action, flush, children }: Props) {
  return (
    <div className="driver-stage">
      <div className="driver">
        <header className="driver__top">
          <div className="grow"><div className="driver__title">{title}</div>{subtitle && <div className="muted small">{subtitle}</div>}</div>
          {cargo && <Badge tone={cargo.warm ? "warn" : "ok"}>Cargo {temperature(cargo.temp)}</Badge>}
        </header>
        <div className={`driver__body enter${flush ? " driver__body--flush" : ""}`}>{children}</div>
        {action && <div className="driver__action">{action}</div>}
        <nav className="driver__tabs" aria-label="Driver app">
          {TABS.map((t) => (
            <NavLink key={t.to} to={t.to} end={t.to === "/driver"} className={({ isActive }) => `driver__tab${isActive ? " active" : ""}`}><Icon name={t.icon} />{t.label}</NavLink>
          ))}
        </nav>
      </div>
    </div>
  );
}
