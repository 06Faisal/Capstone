import { Link } from "react-router-dom";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import { AsyncView, Figure, Figures, LinkButton, Notice, Panel, StopNo, Tag } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { useMyTruck } from "@/lib/myTruck";
import { awayText, isCollect, itemsLine, nextStop, onBoard, openStops, stopTitle } from "@/lib/format";
import { distanceM, useFix } from "@/lib/gps";
import { useAsync, useRefresh } from "@/lib/useAsync";
import { useOutbox } from "@/lib/outbox";
import { cargoChip, withPending, ItemList, routeOf, mustLoadFirst } from "./shared";

export function StopsPage() {
  const truck = useMyTruck();
  const loaded = useAsync(async () => { const route = await routeOf(truck); return { route, doors: await api.getDoorEvents(truck).catch(() => []) }; }, [truck]);
  const { jobs } = useOutbox();
  const state = { ...loaded, data: loaded.data && { ...loaded.data, route: withPending(loaded.data.route, jobs) } };
  useRefresh(loaded.reload, 30_000);  // the office's decisions and changes reach the phone by themselves
  const route = state.data?.route;
  const fix = useFix(truck);
  return (
    <DriverScreen title={truck ? `Truck ${truck}` : "Your truck"} subtitle={route ? `${route.driver}. ${route.truckType} truck, set to ${route.setTemp} °C` : undefined} cargo={route && cargoChip(route)}>
      {!truck ? <Notice>This phone has no truck yet. <Link to="/driver/truck">Choose your truck</Link>.</Notice> : (
        <AsyncView state={state}>{({ route, doors }) => {
          const next = nextStop(route);
          const others = [...openStops(route).filter((s) => s !== next), ...route.stops.filter((s) => s.status === "done").reverse()];
          return (
            <>
              <Figures>
                <Figure label="Stops left" value={openStops(route).length} />
                <Figure label="On board" value={onBoard(route)} />
                <Figure label="Doors open" value={`${doors.reduce((a, d) => a + d.minutes, 0)} min`} />
              </Figures>
              {next ? (
                <section aria-label="Next stop" className="next-stop">
                  <div className="row-between"><span className="muted">Next stop, {next.number} of {route.stops.length}</span>{next.status === "waiting" ? <Tag tone="warn">Waiting for the office</Tag> : <Tag tone="ok">{route.status}</Tag>}</div>
                  <div><div className="next-stop__name">{stopTitle(next)}</div><div className="muted">{next.address}</div></div>
                  <ItemList items={next.items} title={isCollect(next) ? "Take on board here" : "Unload here"} />
                  {mustLoadFirst(route) && <Notice tone="warn">Load the truck at the depot first. Deliveries open once the goods are on board.</Notice>}
                  <div className="muted small">{fix && !mustLoadFirst(route) ? `About ${awayText(distanceM(fix, { lat: next.position[0], lng: next.position[1] }))} from here. ` : ""}Arrive about {next.eta}. {isCollect(next) ? `Collect before ${next.windowUntil}, so ${next.shop} gets it in time.` : `The shop accepts ${next.windowFrom} to ${next.windowUntil}.`}</div>
                  <div className="grid-2">
                    <LinkButton to="/driver/map" variant="secondary"><Icon name="navigate" size={18} />Navigate</LinkButton>
                    {mustLoadFirst(route) ? <LinkButton to="/driver/load">Load the truck</LinkButton> : <LinkButton to={`/driver/unload/${encodeURIComponent(next.stopId)}`}>I have arrived</LinkButton>}
                  </div>
                </section>
              ) : <Notice tone="ok"><b>All deliveries are done.</b> Drive back to the depot.</Notice>}
              <Panel title="Other stops" actions={<Link to="/driver/load" className="small">Loading list</Link>} flush>
                {others.length === 0 ? <p className="empty">No other stops.</p> : (
                  <div className="list">
                    {others.map((s) => (
                      <div key={s.number} className="row-tight" style={{ alignItems: "flex-start" }}>
                        <StopNo n={s.number} done={s.status === "done"} />
                        <span className="grow">
                          <span className="strong" style={{ display: "block" }}>{stopTitle(s)}</span>
                          <span className="muted small">{s.area}. {itemsLine(s.items)}</span>
                        </span>
                        <span className="small muted nowrap right">{s.status === "done" ? <>Done {s.deliveredAt}<br />doors {s.doorMinutes} min</> : `about ${s.eta}`}</span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
            </>
          );
        }}</AsyncView>
      )}
    </DriverScreen>
  );
}
