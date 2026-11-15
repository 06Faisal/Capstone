import { Link } from "react-router-dom";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { AsyncView, Badge, Card, LinkButton, Notice, Stat } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { itemsLine, nextStop, onBoard, openStops } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import { cargoChip, ItemList, routeOf } from "./shared";

export function StopsPage() {
  const truck = useMyTruck();
  const state = useAsync(async () => ({ route: await routeOf(truck), doors: await api.getDoorEvents(truck) }), [truck]);
  const route = state.data?.route;
  return (
    <DriverScreen title={truck ? `Truck ${truck}` : "Your truck"} subtitle={route ? `${route.driver} · ${route.truckType} truck, set to ${route.setTemp} °C` : undefined} cargo={route && cargoChip(route)}>
      <AsyncView state={state}>{({ route, doors }) => {
        const next = nextStop(route);
        const others = [...openStops(route).filter((s) => s !== next), ...route.stops.filter((s) => s.status === "done").reverse()];
        return (
          <>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 8 }}>
              <Stat label="stops left" value={openStops(route).length} />
              <Stat label="items on board" value={onBoard(route)} />
              <Stat label="doors open today" value={`${doors.reduce((a, d) => a + d.minutes, 0)} min`} />
            </div>
            {next ? (
              <section aria-label="Next stop" className="hero">
                <div className="row-between small strong"><span>NEXT STOP · {next.number} OF {route.stops.length}</span><Badge tone="ok">On time</Badge></div>
                <div><div className="hero__name">{next.shop}</div><div>{next.address}</div></div>
                <div className="hero__box"><ItemList items={next.items} /></div>
                <div className="small">Arrive about {next.eta} · shop accepts {next.windowFrom} to {next.windowUntil}</div>
                <div className="grid-2">
                  <LinkButton to="/driver/map" variant="secondary"><Icon name="navigate" />Navigate</LinkButton>
                  <LinkButton to={`/driver/unload/${next.number}`} variant="dark">I have arrived</LinkButton>
                </div>
              </section>
            ) : <Notice><b>All deliveries done.</b> Drive back to the depot.</Notice>}
            <Card flush label="All stops">
              <div className="card__head"><h3>After this stop, and done</h3><Link to="/driver/load" className="strong small">Loading</Link></div>
              {others.map((s) => (
                <div key={s.number} className="card__row row" style={{ flexWrap: "nowrap" }}>
                  <span className={`stop-dot${s.status === "done" ? " stop-dot--done" : ""}`}>{s.status === "done" ? <Icon name="check" size={16} /> : s.number}</span>
                  <span className="grow">
                    <span className="row-between" style={{ flexWrap: "nowrap" }}><b>{s.shop}</b><span className="small strong muted" style={{ whiteSpace: "nowrap" }}>{s.status === "done" ? `${s.deliveredAt} · doors ${s.doorMinutes} min` : `about ${s.eta}`}</span></span>
                    <span className="muted small">{s.area} · {itemsLine(s.items)}</span>
                  </span>
                </div>
              ))}
            </Card>
          </>
        );
      }}</AsyncView>
    </DriverScreen>
  );
}
