import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { Icon, type IconName } from "@/components/Icon";
import { Tag } from "@/components/ui";
import { temperature } from "@/lib/format";
import { useGps } from "@/lib/gps";
import { useMyTruck } from "@/lib/myTruck";
import "./DriverLayout.css";

const TABS: { to: string; label: string; icon: IconName }[] = [
  { to: "/driver", label: "Stops", icon: "plan" },
  { to: "/driver/map", label: "Map", icon: "map" },
  { to: "/driver/truck", label: "Truck", icon: "truck" },
  { to: "/driver/help", label: "Report", icon: "alert" },
];

interface Props {
  title: string;
  subtitle?: string;
  /** Cargo temperature in the top bar. */
  cargo?: { temp: number; warm: boolean };
  /** Buttons pinned above the tab bar, within thumb reach. */
  action?: ReactNode;
  flush?: boolean;
  children: ReactNode;
}

/** The frame around every driver screen: top bar, content, pinned action, bottom tabs. */
const GPS_TEXT = { starting: "GPS starting", on: "GPS on", denied: "GPS blocked", unavailable: "No GPS" } as const;

export function DriverScreen({ title, subtitle, cargo, action, flush, children }: Props) {
  const truck = useMyTruck();
  const gps = useGps(truck);
  return (
    <div className="driver-stage">
      <div className="driver">
        <header className="driver__top">
          <div className="grow"><div className="driver__title">{title}</div>{subtitle && <div className="muted small">{subtitle}</div>}</div>
          <div className="driver__chips">
            {cargo && <Tag tone={cargo.warm ? "warn" : "ok"}>Cargo {temperature(cargo.temp)}</Tag>}
            {truck && <Tag tone={gps === "on" ? "ok" : gps === "starting" ? undefined : "warn"}>{GPS_TEXT[gps]}</Tag>}
          </div>
        </header>
        {truck && gps === "denied" && <div className="driver__gps-off">Location is blocked, so the office cannot see where you are. Allow location for this site in the browser settings.</div>}
        <div className={`driver__body${flush ? " driver__body--flush" : ""}`}>{children}</div>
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
