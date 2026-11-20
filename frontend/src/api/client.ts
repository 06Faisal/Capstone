import type { CheckItem, CheckResult, DaySummary, DeliveryRecord, DoorEvent, Meta, NewOrder, NewProduct, NewTruck, Order, Plan, Problem, ProblemKind, Product, Route, Session, TemperatureResult, Truck } from "./types";

/** Everything the screens can ask the backend for. Screens only ever call `api.something()`. */
export interface Api {
  /** Whether this browser is signed in, and whether the site asks for a password at all. */
  getSession(): Promise<Session>;
  signIn(password: string): Promise<void>;
  signOut(): Promise<void>;
  /** Units, kinds of product, truck types and the depot. */
  getMeta(): Promise<Meta>;
  getProducts(): Promise<Product[]>;
  /** Saves a product typed in an order, so it is found next time. */
  addProduct(product: NewProduct): Promise<Product>;
  /** Which truck each line needs, what it is kept apart from, and clashes inside the delivery. */
  check(items: CheckItem[]): Promise<CheckResult>;
  getOrders(): Promise<Order[]>;
  addOrder(order: NewOrder): Promise<Order>;
  /** Changes an order; the plan follows. */
  updateOrder(id: string, order: NewOrder): Promise<Order>;
  removeOrder(id: string): Promise<void>;
  getTrucks(): Promise<Truck[]>;
  addTruck(truck: NewTruck): Promise<Truck>;
  setTruckAvailable(id: string, available: boolean): Promise<void>;
  removeTruck(id: string): Promise<void>;
  getPlan(): Promise<Plan>;
  /** Plans the day again with the current orders and trucks; clears what was recorded today. */
  rebuildPlan(): Promise<Plan>;
  getProblems(): Promise<Problem[]>;
  chooseOption(problemId: string, optionId: string): Promise<Problem>;
  getSummary(): Promise<DaySummary>;
  getDriverRoute(truckId: string): Promise<Route>;
  getDoorEvents(truckId: string): Promise<DoorEvent[]>;
  recordLoading(truckId: string, doorSeconds: number, stopsLoaded: number): Promise<void>;
  recordDelivery(record: DeliveryRecord): Promise<void>;
  reportProblem(truckId: string, kind: ProblemKind, note: string): Promise<Problem>;
  /** A temperature read off the truck display. Too warm raises a cooling problem for the office. */
  recordTemperature(truckId: string, tempC: number): Promise<TemperatureResult>;
}
