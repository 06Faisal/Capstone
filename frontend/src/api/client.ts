import type { BulkResult, Category, CheckItem, HistoryDay, OrderView, CheckResult, DaySummary, DeliveryRecord, DoorEvent, Meta, NewOrder, NewProduct, NewTruck, Order, Plan, Problem, ProblemKind, Product, Route, Session, Signature, StopMove, TemperatureResult, TraitsSuggestion, Truck } from "./types";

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
  /** Suggested properties of a product typed in for the first time (Gemini when set up). */
  suggestTraits(name: string, category: Category): Promise<TraitsSuggestion>;
  /** Which truck each line needs, what it is kept apart from, and clashes inside the delivery. */
  check(items: CheckItem[]): Promise<CheckResult>;
  /** Today's orders, with whether each was delivered. */
  getOrders(): Promise<OrderView[]>;
  /** Finished days, newest first. */
  getHistory(): Promise<HistoryDay[]>;
  /** Today so far, in the same form as a filed day. */
  getToday(): Promise<HistoryDay>;
  getHistorySignature(historyId: string, truckId: string, orderId: string): Promise<Signature>;
  addOrder(order: NewOrder): Promise<Order>;
  /** Up to 10 orders from an uploaded list; each is added on its own, and the ones that could not be are explained. */
  addOrders(orders: NewOrder[]): Promise<BulkResult>;
  /** Changes an order; the plan follows. */
  updateOrder(id: string, order: NewOrder): Promise<Order>;
  removeOrder(id: string): Promise<void>;
  getTrucks(): Promise<Truck[]>;
  addTruck(truck: NewTruck): Promise<Truck>;
  setTruckAvailable(id: string, available: boolean): Promise<void>;
  removeTruck(id: string): Promise<void>;
  getPlan(): Promise<Plan>;
  /** Plans the day again with the current orders and trucks. What happened so far is filed in the History first. */
  rebuildPlan(): Promise<Plan>;
  /** Move one delivery to another truck or place; refused with the reason if a rule would break. */
  moveStop(move: StopMove): Promise<Plan>;
  getProblems(): Promise<Problem[]>;
  chooseOption(problemId: string, optionId: string): Promise<Problem>;
  getSummary(): Promise<DaySummary>;
  /** The receiver's signature for one delivery. */
  getSignature(truckId: string, orderId: string): Promise<Signature>;
  getDriverRoute(truckId: string): Promise<Route>;
  getDoorEvents(truckId: string): Promise<DoorEvent[]>;
  recordLoading(truckId: string, doorSeconds: number, stopsLoaded: number): Promise<void>;
  recordDelivery(record: DeliveryRecord): Promise<void>;
  reportProblem(truckId: string, kind: ProblemKind, note: string): Promise<Problem>;
  /** The phone's GPS position, about every 30 seconds. */
  sendPosition(truckId: string, lat: number, lng: number, accuracyM: number): Promise<void>;
  /** A temperature read off the truck display. Too warm raises a cooling problem for the office. */
  recordTemperature(truckId: string, tempC: number): Promise<TemperatureResult>;
}
