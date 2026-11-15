import { api } from "@/api";
import { ThemePicker } from "@/components/ThemePicker";
import { AsyncView, Card, LinkButton, Stat } from "@/components/ui";
import { DriverScreen, MY_TRUCK } from "@/layout/DriverLayout";
import { isWarm, onBoard, temperature } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import { cargoChip } from "./shared";

export function TruckPage() {
  const state = useAsync(async () => ({ route: await api.getDriverRoute(MY_TRUCK), doors: await api.getDoorEvents(MY_TRUCK) }));
  const route = state.data?.route;
  return (
    <DriverScreen title={`Truck ${MY_TRUCK}`} subtitle={route ? `${route.truckType} truck · ${onBoard(route)} items on board` : undefined} cargo={route && cargoChip(route)}
      action={<LinkButton to="/driver/help" variant="secondary" block>Cooling not working? Report it</LinkButton>}>
      <AsyncView state={state}>{({ route, doors }) => {
        const warm = isWarm(route);
        return (
          <>
            <Card tone={warm ? "warn" : undefined} label="Cargo temperature">
              <div className="strong" style={{ color: warm ? "var(--warn)" : "var(--ok)" }}>{warm ? "Cargo is a little warm" : "Cargo temperature is normal"}</div>
              <div><span className="big-number" style={{ fontSize: 48, color: warm ? "var(--warn)" : "var(--ink)" }}>{temperature(route.cargoTemp)}</span> <span>should be {route.setTemp} °C</span></div>
              {warm && <p className="small">Keep the doors shut until the next stop so it can cool down again.</p>}
            </Card>
            <div className="grid-2"><Stat label="Cooling unit" value="Working" tone="ok" /><Stat label="Doors right now" value="Closed" /></div>
            <Card flush label="Door openings today">
              <div className="card__head"><h3>Door openings today</h3><b>{doors.reduce((a, d) => a + d.minutes, 0)} min</b></div>
              {doors.map((d) => (
                <div key={d.place + d.time} className="card__row row-between" style={{ flexWrap: "nowrap" }}><span><b>{d.place}</b><span className="muted small" style={{ display: "block" }}>{d.time} · {d.detail}</span></span><b style={{ whiteSpace: "nowrap" }}>{d.minutes} min</b></div>
              ))}
            </Card>
            <Card label="Colours"><div className="row-between"><b>Colours</b><ThemePicker /></div></Card>
          </>
        );
      }}</AsyncView>
    </DriverScreen>
  );
}
