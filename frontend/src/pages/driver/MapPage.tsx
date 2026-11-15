import { MapView } from "@/components/MapView";
import { AsyncView, Card, LinkButton, Notice } from "@/components/ui";
import { DriverScreen } from "@/layout/DriverLayout";
import { nextStop } from "@/lib/format";
import { cargoChip, ItemList, useMyRoute } from "./shared";

export function MapPage() {
  const state = useMyRoute();
  const route = state.data;
  const next = route && nextStop(route);
  return (
    <DriverScreen flush title={next ? `To stop ${next.number} of ${route.stops.length}` : "Map"} subtitle={route ? `Truck ${route.truckId}` : undefined} cargo={route ? cargoChip(route) : undefined}
      action={next && <>
        <LinkButton to={`https://www.google.com/maps/dir/?api=1&destination=${next.position[0]},${next.position[1]}`} variant="secondary" block>Open turn-by-turn in Google Maps</LinkButton>
        <LinkButton to={`/driver/unload/${next.number}`} block large>I have arrived</LinkButton>
      </>}>
      <AsyncView state={state}>{(route) => {
        const next = nextStop(route);
        if (!next) return <div style={{ padding: 16 }}><Notice>All deliveries done.</Notice></div>;
        const center: [number, number] = [(route.position[0] + next.position[0]) / 2, (route.position[1] + next.position[1]) / 2];
        return (
          <>
            <MapView routes={[route]} selectedId={route.truckId} center={center} zoom={14} height={340} driverView />
            <div className="stack-sm" style={{ padding: "12px 16px" }}>
              <div className="row-between"><h2>{next.shop}</h2><b style={{ color: "var(--ok)" }}>{next.eta} · open till {next.windowUntil}</b></div>
              <div>{next.address}</div>
              <Card><ItemList items={next.items} /></Card>
            </div>
          </>
        );
      }}</AsyncView>
    </DriverScreen>
  );
}
