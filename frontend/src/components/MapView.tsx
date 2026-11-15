import { Fragment, useEffect } from "react";
import L from "leaflet";
import { MapContainer, Marker, Polyline, TileLayer, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import type { LatLng, Route } from "@/api/types";

/**
 * The live map: free OpenStreetMap tiles drawn with Leaflet. Zoom, drag and pinch work out of the box.
 * To use another map style, change TILE_URL and ATTRIBUTION below.
 */
const TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

const html = (className: string, text = "", style = "") => L.divIcon({ className: "", html: `<span class="${className}" style="${style}">${text}</span>`, iconSize: [0, 0] });

function Follow({ center, zoom, height }: { center: LatLng; zoom: number; height: number }) {
  const map = useMap();
  useEffect(() => { map.invalidateSize(); }, [map, height]);
  useEffect(() => { map.flyTo(center, zoom, { duration: 0.8 }); }, [map, center[0], center[1], zoom]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

interface Props {
  routes: Route[];
  depot?: LatLng;
  /** The highlighted truck: its route is drawn thick and its stops are numbered. */
  selectedId?: string;
  onSelect?: (truckId: string) => void;
  center: LatLng;
  zoom?: number;
  height?: number;
  /** Driver view: show a "you are here" dot instead of truck labels. */
  driverView?: boolean;
}

export function MapView({ routes, depot, selectedId, onSelect, center, zoom = 12, height = 560, driverView }: Props) {
  return (
    <div className="map" style={{ height }}>
      <MapContainer center={center} zoom={zoom} style={{ height: "100%", width: "100%" }} scrollWheelZoom>
        <TileLayer url={TILE_URL} attribution={ATTRIBUTION} />
        <Follow center={center} zoom={zoom} height={height} />
        {routes.map((r) => {
          const selected = r.truckId === selectedId;
          const weight = selected ? 7 : 4;
          const pick = { click: () => onSelect?.(r.truckId) };
          return (
            <Fragment key={r.truckId}>
              <Polyline positions={[...r.driven, ...r.remaining]} pathOptions={{ color: "#ffffff", weight: weight + 4, opacity: selected ? 1 : 0.7 }} eventHandlers={pick} />
              <Polyline positions={r.driven} pathOptions={{ color: r.color, weight, opacity: 0.4 }} eventHandlers={pick} />
              <Polyline positions={r.remaining} pathOptions={{ color: r.color, weight, opacity: selected || !selectedId ? 1 : 0.55 }} eventHandlers={pick} />
              {selected && r.stops.map((s) => (
                <Marker key={s.number} position={s.position} icon={html(`map-stop${s.status === "done" ? " map-stop--done" : ""}`, String(s.number), `border-color:${r.color}`)} title={`${s.number}. ${s.shop}, ${s.area}`} />
              ))}
              {driverView
                ? <Marker position={r.position} icon={html("map-you")} title="You are here" zIndexOffset={500} />
                : <Marker position={r.position} icon={html("map-pill", r.truckId, `background:${r.color}`)} title={`Truck ${r.truckId}`} eventHandlers={pick} zIndexOffset={selected ? 500 : 100} />}
            </Fragment>
          );
        })}
        {depot && <Marker position={depot} icon={html("map-depot", "Depot")} title="Depot" />}
      </MapContainer>
    </div>
  );
}
