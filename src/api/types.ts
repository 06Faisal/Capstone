/** The shapes of all data the screens use. The backend must return these. */

export type TruckType = "chilled" | "frozen";
export type Freshness = "Good" | "OK" | "Watch";
export type Unit = "crates" | "boxes" | "kg" | "litres";
export type LatLng = [number, number];

export interface Product {
  name: string;
  truckType: TruckType;
  shelfLifeDays: number;
  /** Products that must not share a truck with this one, with the reason. */
  keepApart: { product: string; reason: string }[];
}

export interface OrderItem {
  product: string;
  quantity: number;
  unit: Unit;
  /** Text such as "5 days"; "looked up" when the app finds it itself. */
  shelfLife: string;
}

export interface Order {
  id: string;
  shop: string;
  pickup: string;
  drop: string;
  items: OrderItem[];
  deliverFrom: string;
  deliverUntil: string;
  packedOn: string;
}
export type NewOrder = Omit<Order, "id">;

export interface Truck {
  id: string;
  type: TruckType;
  capacity: number;
  driver: string;
  role: string;
  availableToday: boolean;
}
export type NewTruck = Omit<Truck, "availableToday" | "role">;

export interface StopItem { name: string; quantity: number; unit: Unit; whereInTruck: string; }

export interface Stop {
  number: number;
  shop: string;
  area: string;
  address: string;
  position: LatLng;
  items: StopItem[];
  windowFrom: string;
  windowUntil: string;
  eta: string;
  freshness: Freshness;
  status: "done" | "next" | "waiting" | "later";
  deliveredAt?: string;
  doorMinutes?: number;
}

export interface Route {
  truckId: string;
  truckType: TruckType;
  driver: string;
  color: string;
  status: "On time" | "Running late" | "Broken down";
  cargoTemp: number;
  setTemp: number;
  km: number;
  loadedCrates: number;
  capacity: number;
  driven: LatLng[];
  remaining: LatLng[];
  position: LatLng;
  stops: Stop[];
}

export interface Plan {
  date: string;
  depotName: string;
  depot: LatLng;
  estimatedCost: number;
  totalKm: number;
  checks: string[];
  routes: Route[];
}

export interface ProblemOption {
  id: string;
  name: string;
  description: string;
  estimatedCost: number;
  onTime: string;
  totalDelay: string;
  extraKm: number;
  recommended: boolean;
  note: string;
  effects: { place: string; product: string; closes: string; eta: string; late: boolean; freshness: Freshness }[];
}

export interface Problem {
  id: string;
  truckId: string;
  title: string;
  summary: string;
  raisedAt: string;
  options: ProblemOption[];
  chosenOptionId?: string;
}

export interface DoorEvent { place: string; time: string; detail: string; minutes: number; }

export interface DaySummary {
  delivered: string; onTime: string; fresh: string; cost: number; costNote: string;
  events: { time: string; title: string; detail: string }[];
  trucks: { id: string; text: string }[];
}

export interface DeliveryRecord {
  truckId: string;
  stopNumber: number;
  doorSeconds: number;
  delivered: { name: string; delivered: number; expected: number; unit: Unit }[];
  receivedBy: string;
  damaged: boolean;
}
