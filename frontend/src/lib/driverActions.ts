import type { DeliveryRecord, Problem, ProblemKind, TemperatureResult } from "@/api/types";
import { submit } from "./outbox";
import { currentFix } from "./gps";

/**
 * What the driver sends to the office. Each goes through the outbox, so it is kept on the phone when there is no signal
 * and sent later. `sent: false` means it is waiting to be sent.
 */
const path = (truck: string, what: string) => `/driver/${encodeURIComponent(truck)}/${what}`;

export const loadTruck = (truck: string, doorSeconds: number, stopsLoaded: number) =>
  submit<void>({ truck, kind: "loading", label: "Loading at the depot", path: path(truck, "loading"), body: { doorSeconds, stopsLoaded, position: currentFix() } });

/** Goods handed over at a shop, or collected for one (`label` says which, e.g. "Delivery to Fresh Mart"). */
export const deliver = (record: DeliveryRecord, label: string) =>
  submit<void>({ truck: record.truckId, kind: "delivery", label, stopId: record.stopId, path: path(record.truckId, "deliveries"), body: { ...record, position: record.position ?? currentFix() } });

export const readTemperature = (truck: string, tempC: number) =>
  submit<TemperatureResult>({ truck, kind: "temperature", label: `Temperature ${tempC} °C`, path: path(truck, "temperature"), body: { tempC } });

export const report = (truck: string, kind: ProblemKind, note: string, title: string) =>
  submit<Problem>({ truck, kind: "problem", label: `Report: ${title}`, path: path(truck, "problems"), body: { kind, note } });
