import { Fragment, useEffect } from "react";
import L from "leaflet";
import { MapContainer, Marker, Polyline, TileLayer, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import type { Depot, LatLng, Route } from "@/api/types";

/**
 * The live map: free OpenStreetMap tiles drawn with Leaflet. Zoom, drag and pinch work out of the box.
 * To use another map style, change TILE_URL and ATTRIBUTION below.
 */
const TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

/**
 * A map label. It is built as an element and the text is set as text, so nothing typed by a user
 * (a truck name, for example) can ever be read by the browser as HTML.
 */
function label(className: string, text = "", colour?: { property: "background" | "borderColor"; value: string }) {
  const el = document.createElement("span");
  el.className = className;
  el.textContent = text;
  if (colour && /^#[0-9a-fA-F]{6}$/.test(colour.value)) el.style[colour.property] = colour.value;
  return L.divIcon({ className: "", html: el, iconSize: [0, 0] });
}

function Follow({ center, zoom, height }: { center: LatLng; zoom: number; height: number | string }) {
  const map = useMap();
  useEffect(() => { map.invalidateSize(); }, [map, height]);
  useEffect(() => { map.flyTo(center, zoom, { duration: 0.8 }); }, [map, center[0], center[1], zoom]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

interface Props {
  routes: Route[];
  /** Depots to mark; the first is the main one. */
  depots?: Depot[];
  /** The highlighted truck: its route is drawn thick and its stops are numbered. */
  selectedId?: string;
  onSelect?: (truckId: string) => void;
  center: LatLng;
  zoom?: number;
  height?: number | string;
  /** Driver view: show a "you are here" dot instead of truck labels. */
  driverView?: boolean;
  /** Inside a panel: no border or rounded corners of its own. */
  flat?: boolean;
}

export function MapView({ routes, depots = [], selectedId, onSelect, center, zoom = 12, height = 560, driverView, flat }: Props) {
  return (
    <div className="map" style={flat ? { height, border: 0, borderRadius: 0 } : { height }}>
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
                <Marker key={s.number} position={s.position} icon={label(`map-stop${s.kind === "collect" ? " map-stop--collect" : ""}${s.status === "done" ? " map-stop--done" : ""}`, String(s.number), { property: "borderColor", value: r.color })} title={`${s.number}. ${s.kind === "collect" ? `Collect for ${s.shop}` : s.shop}, ${s.area}`} />
              ))}
              {driverView
                ? <Marker position={r.position} icon={label("map-you")} title="You are here" zIndexOffset={500} />
                : <Marker position={r.position} icon={label("map-pill", r.truckId, { property: "background", value: r.color })} title={`Truck ${r.truckId}`} eventHandlers={pick} zIndexOffset={selected ? 500 : 100} />}
            </Fragment>
          );
        })}
        {depots.map((d, i) => <Marker key={`${d.position}`} position={d.position} icon={label("map-depot", i === 0 ? "Depot" : d.name)} title={d.name} />)}
      </MapContainer>
    </div>
  );
}
