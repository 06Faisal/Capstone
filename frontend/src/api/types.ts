/**
 * Data shapes, taken from the backend. Do not edit `schema.ts` by hand:
 * change backend/app/models.py, then run `npm run gen:api`.
 * "-Input" is what you send (fields with defaults may be left out), "-Output" what the server returns.
 */
import type { components } from "./schema";

type S = components["schemas"];

export type Product = S["Product-Output"];
export type NewProduct = S["Product-Input"];
export type Unit = Product["defaultUnit"];
export type Category = Product["category"];
export type TruckType = S["Truck"]["type"];
export type Freshness = S["Stop"]["freshness"];
export type LatLng = S["Route"]["position"];
export type ProblemKind = S["ProblemReport"]["kind"];

export type OrderItem = S["OrderItem-Input"];
export type NewOrder = S["NewOrder"];
export type Order = S["Order"];
export type BulkResult = S["BulkResult"];
export type OrderView = S["OrderView"];
export type HistoryDay = S["HistoryDay"];
export type HistoryDelivery = S["HistoryDelivery"];
export type MissedDelivery = S["MissedDelivery"];
export type NewTruck = S["NewTruck"];
export type Truck = S["Truck"];
export type TruckView = S["TruckView"];
export type DriverCode = S["DriverCode"];

export type StopItem = S["StopItem"];
export type Stop = S["Stop"];
export type Route = S["Route"];
export type Plan = S["Plan"];
export type Depot = S["Depot"];
export type StopMove = S["StopMove"];
export type ProblemOption = S["ProblemOption"];
export type Problem = S["Problem"];
export type DoorEvent = S["DoorEvent"];
export type DaySummary = S["DaySummary"];
export type DeliveryRecord = S["DeliveryRecord"];
export type Reading = S["Reading"];
export type StaleGoods = S["StaleGoods"];
export type Signature = S["Signature"];
export type Traits = Required<S["Traits"]>;
export type TraitsSuggestion = S["TraitsSuggestion"];
export type TemperatureResult = S["TemperatureResult"];
export type Permission = S["Permission"];
export type SignInTicket = S["SignInTicket"];
export type SignInAnswer = S["SignInAnswer"];
export type SignInRequestView = S["SignInRequestView"];
export type Prices = S["Prices-Output"];
export type GpsFix = S["GpsFix"];

export type Meta = S["Meta"];
export type Session = S["Session"];
export type User = S["User"];
export type NewUser = S["NewUser"];
export type UserChange = S["UserChange"];
export type Access = S["User"]["access"];
export type AuditEntry = S["AuditEntry"];
export type SignInAlert = S["SignInAlert"];
export type CheckItem = S["CheckItem"];
export type CheckResult = S["CheckResult"];
export type CheckLine = S["CheckLine"];
