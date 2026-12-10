import { useEffect, useSyncExternalStore } from "react";
import { api } from "@/api";

/**
 * Sends the phone's GPS position to the office while the driver app is open: at most every 30 seconds,
 * or sooner after moving more than 100 m. One watcher for the whole app, so changing screens does not restart it.
 * Phones pause web pages that are not on screen, so positions stop while the app is in the background.
 */
export type GpsStatus = "starting" | "on" | "denied" | "unavailable";

const EVERY_MS = 30_000;
const MOVED_M = 100;
let status: GpsStatus = "starting";
let lastSent: { at: number; lat: number; lng: number } | null = null;
/** The newest position the phone gave, sent or not. Loading and deliveries carry it, so the server sees where they happened. */
export type Fix = { lat: number; lng: number; accuracyM: number; at: number };
let lastFix: Fix | null = null;
const FIX_FRESH_MS = 2 * 60_000;
let watchId: number | null = null;
let truck = "";
const listeners = new Set<() => void>();
const set = (s: GpsStatus) => { if (s !== status) { status = s; listeners.forEach((l) => l()); } };

function metres(a: { lat: number; lng: number }, b: { lat: number; lng: number }) {
  const r = Math.PI / 180, x = (b.lng - a.lng) * r * Math.cos(((a.lat + b.lat) / 2) * r), y = (b.lat - a.lat) * r;
  return Math.sqrt(x * x + y * y) * 6_371_000;
}

function onFix(p: GeolocationPosition) {
  lastFix = { lat: p.coords.latitude, lng: p.coords.longitude, accuracyM: Math.round(p.coords.accuracy || 0), at: Date.now() };
  if (status === "on") listeners.forEach((l) => l());  // screens showing the distance to a stop follow the truck
  set("on");
  const fix = { lat: p.coords.latitude, lng: p.coords.longitude };
  const now = Date.now();
  if (lastSent && now - lastSent.at < EVERY_MS && metres(lastSent, fix) < MOVED_M) return;
  lastSent = { at: now, ...fix };
  void api.sendPosition(truck, fix.lat, fix.lng, Math.round(p.coords.accuracy || 0)).catch(() => { lastSent = null; });
}

function start(truckId: string) {
  if (truckId === truck && watchId !== null) return;
  stop();
  truck = truckId;
  if (!truckId) return;
  if (!("geolocation" in navigator)) return set("unavailable");
  watchId = navigator.geolocation.watchPosition(onFix,
    (e) => set(e.code === e.PERMISSION_DENIED ? "denied" : "unavailable"),
    { enableHighAccuracy: true, maximumAge: 15_000, timeout: 60_000 });
}

function stop() {
  if (watchId !== null) navigator.geolocation.clearWatch(watchId);
  watchId = null; lastSent = null; lastFix = null;
}

/** Where the phone is now, if it knew in the last two minutes; null otherwise. */
export function currentFix(): { lat: number; lng: number; accuracyM: number } | null {
  if (!lastFix || Date.now() - lastFix.at > FIX_FRESH_MS) return null;
  return { lat: lastFix.lat, lng: lastFix.lng, accuracyM: lastFix.accuracyM };
}

/** The phone's position, updated as it moves (null until GPS has one). */
export function useFix(truckId: string) {
  useGps(truckId);
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => lastFix);
}

/** Metres between two points (accurate enough for a few kilometres). */
export function distanceM(a: { lat: number; lng: number }, b: { lat: number; lng: number }) { return metres(a, b); }

/** Starts sharing this truck's position and returns how it is going. */
export function useGps(truckId: string): GpsStatus {
  useEffect(() => { start(truckId); }, [truckId]);
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => status);
}
