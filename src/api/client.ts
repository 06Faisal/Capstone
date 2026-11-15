import type { DaySummary, DeliveryRecord, DoorEvent, NewOrder, NewProduct, NewTruck, Order, Plan, Problem, Product, Route, Truck } from "./types";

/**
 * Everything the screens can ask for. Screens only ever call `api.something()`.
 * There are two implementations: sample data (src/api/sample) and the real
 * backend (src/api/http.ts). Switch with VITE_API in the .env file.
 */
export interface Api {
  getProducts(): Promise<Product[]>;
  /** Saves a product typed in an order, so it is found next time. */
  addProduct(product: NewProduct): Promise<Product>;
  getOrders(): Promise<Order[]>;
  addOrder(order: NewOrder): Promise<Order>;
  removeOrder(id: string): Promise<void>;
  getTrucks(): Promise<Truck[]>;
  addTruck(truck: NewTruck): Promise<Truck>;
  setTruckAvailable(id: string, available: boolean): Promise<void>;
  getPlan(): Promise<Plan>;
  getProblems(): Promise<Problem[]>;
  chooseOption(problemId: string, optionId: string): Promise<void>;
  getSummary(): Promise<DaySummary>;
  getDriverRoute(truckId: string): Promise<Route>;
  getDoorEvents(truckId: string): Promise<DoorEvent[]>;
  recordLoading(truckId: string, doorSeconds: number, stopsLoaded: number): Promise<void>;
  recordDelivery(record: DeliveryRecord): Promise<void>;
  reportProblem(truckId: string, kind: string, note: string): Promise<void>;
}
