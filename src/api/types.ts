/** The shapes of all data the screens use. The backend must return these. */

export type TruckType = "chilled" | "cool" | "frozen";
export type Freshness = "Good" | "OK" | "Watch";
export type LatLng = [number, number];

/** Units a quantity can be entered in. Add one here and it appears in the order form. */
export const UNITS = ["kg", "litres", "crates", "boxes", "packets", "trays", "pieces", "vials", "doses"] as const;
export type Unit = (typeof UNITS)[number];

/** Kinds of product. Rules about what may travel together are written per kind (src/lib/compatibility.ts). */
export const CATEGORIES = ["dairy", "fish and seafood", "meat and poultry", "eggs", "fruit (chill-safe)", "fruit (keep cool, not cold)", "vegetables and greens", "frozen food", "vaccines and medicines", "other"] as const;
export type Category = (typeof CATEGORIES)[number];

export interface Product {
  name: string;
  category: Category;
  /** Safe storage range in °C. */
  storageMinC: number;
  storageMaxC: number;
  /** How long it stays fresh (or usable) when kept in that range. */
  shelfLifeHours: number;
  defaultUnit: Unit;
  /** True if it gives off ethylene gas, which ripens and yellows other produce. */
  ethyleneProducer?: boolean;
  /** True if ethylene gas from other produce damages it. */
  ethyleneSensitive?: boolean;
}
export type NewProduct = Product;

export interface OrderItem {
  product: string;
  category: Category;
  quantity: number;
  unit: Unit;
  shelfLifeHours: number;
  storageMinC: number;
  storageMaxC: number;
  /** "list" when the values came from the product list, "entered" when typed in the order. */
  source: "list" | "entered";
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
