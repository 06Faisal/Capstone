import { api } from "@/api";
import { ThemeToggle } from "@/components/ThemeToggle";
import { AsyncView, Field, Figure, Figures, LinkButton, Panel, Select } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { setMyTruck, useMyTruck } from "@/lib/myTruck";
import { signOut } from "@/lib/session";
import { isWarm, onBoard, temperature } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import { cargoChip, routeOf } from "./shared";

/** Which truck this phone belongs to: any truck with a route today. */
function TruckChooser({ truck }: { truck: string }) {
  const plan = useAsync(() => api.getPlan());
  const ids = plan.data?.routes.map((r) => r.truckId) ?? [];
  return (
    <Panel>
      <Field label="This phone is for truck" hint={plan.data && ids.length === 0 ? "No truck has a route today." : undefined}>{(id) => (
        <Select id={id} value={truck} onChange={(e) => setMyTruck(e.target.value)}>
          {!truck && <option value="">Choose…</option>}
          {(ids.includes(truck) || !truck ? ids : [truck, ...ids]).map((t) => <option key={t}>{t}</option>)}
        </Select>
      )}</Field>
    </Panel>
  );
}

export function TruckPage() {
  const truck = useMyTruck();
  const state = useAsync(async () => { const route = await routeOf(truck); return { route, doors: await api.getDoorEvents(truck) }; }, [truck]);
  const route = state.data?.route;
  return (
    <DriverScreen title={truck ? `Truck ${truck}` : "Your truck"} subtitle={route ? `${route.truckType} truck, ${onBoard(route)} on board` : undefined} cargo={route && cargoChip(route)}
      action={<LinkButton to="/driver/help" variant="secondary" block>Report a cooling problem</LinkButton>}>
      <TruckChooser truck={truck} />
      {truck && <AsyncView state={state}>{({ route, doors }) => {
        const warm = isWarm(route);
        return (
          <>
            <Panel tone={warm ? "warn" : undefined}>
              <div className="muted">Cargo temperature</div>
              <div className="row-tight" style={{ alignItems: "baseline" }}><span className={`door__clock${warm ? " text-warn" : ""}`}>{temperature(route.cargoTemp)}</span><span className="muted">should be {route.setTemp} °C</span></div>
              <div className={`strong ${warm ? "text-warn" : "text-ok"}`} style={{ marginTop: 6 }}>{warm ? "A little warm. Keep the doors shut until the next stop." : "Normal"}</div>
            </Panel>
            <Figures>
              <Figure label="Cooling unit" value={route.status === "Cooling failed" ? "Not working" : "Working"} tone={route.status === "Cooling failed" ? "warn" : undefined} />
              <Figure label="Doors open today" value={`${doors.reduce((a, d) => a + d.minutes, 0)} min`} />
            </Figures>
            <Panel title="Door openings today" flush>
              {doors.length === 0 ? <p className="empty">The doors have not been opened yet.</p> : (
                <div className="list">
                  {doors.map((d) => (
                    <div key={d.place + d.time} className="row-between"><span><span className="strong">{d.place}</span><span className="muted small" style={{ display: "block" }}>{d.time}. {d.detail}</span></span><span className="strong nowrap">{d.minutes} min</span></div>
                  ))}
                </div>
              )}
            </Panel>
          </>
        );
      }}</AsyncView>}
      <div className="row-between"><ThemeToggle /><button type="button" className="btn btn--ghost btn--small" onClick={() => void signOut()}>Sign out</button></div>
    </DriverScreen>
  );
}
