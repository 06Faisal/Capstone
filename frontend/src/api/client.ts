import type { GpsFix, AuditEntry, SignInAlert, BulkResult, Category, CheckItem, HistoryDay, OrderView, CheckResult, DaySummary, DoorEvent, Meta, NewOrder, NewProduct, NewTruck, NewUser, Order, Permission, Plan, Prices, SignInAnswer, SignInRequestView, SignInTicket, Problem, Product, Route, Session, Signature, StopMove, TraitsSuggestion, Truck, TruckView, DriverCode, User, UserChange } from "./types";

/** Everything the screens can ask the backend for. Screens only ever call `api.something()`.
 * The driver's own records (loading, deliveries, temperatures, reports) go through lib/driverActions, which keeps them
 * on the phone when there is no signal. */
type GpsFixOrNull = GpsFix | null;

export interface Api {
  /** Whether this browser is signed in, as the office or as one truck's driver, and whether the site asks at all. */
  getSession(): Promise<Session>;
  /** Office staff with their username and password; the site's owner with "owner" and the site password. */
  signIn(username: string, password: string): Promise<void>;
  /** A driver, with their truck's number and the code from the office: only that truck. */
  signInDriver(truckId: string, code: string): Promise<void>;
  /** A driver's phone asks the office to let it in (no code); then waits for the answer with the ticket's secret. */
  askSignIn(truckId: string): Promise<SignInTicket>;
  waitSignIn(id: string, secret: string): Promise<SignInAnswer>;
  /** Phones waiting to be let in, for the office; and the office's answer. */
  getSignInRequests(): Promise<SignInRequestView[]>;
  decideSignIn(id: string, allow: boolean): Promise<void>;
  signOut(): Promise<void>;
  /** Signs this account out on every device, this one too. */
  signOutEverywhere(): Promise<void>;
  /** Changes the signed-in person's own password; their other devices are signed out. */
  changePassword(current: string, next: string): Promise<void>;
  /** Office accounts (admins only). */
  getUsers(): Promise<User[]>;
  addUser(user: NewUser): Promise<User>;
  changeUser(username: string, change: UserChange): Promise<User>;
  /** Sets a new password for someone who forgot theirs; every device of theirs is signed out. */
  resetPassword(username: string, password: string): Promise<void>;
  removeUser(username: string): Promise<void>;
  /** The activity log, newest first: who changed what and when, and every sign-in (admins only). */
  getAudit(): Promise<AuditEntry[]>;
  /** Refused sign-ins in the last 24 hours (admins only). */
  getSignInAlert(): Promise<SignInAlert>;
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
  /** Finished days, newest first, a few at a time: after the day `before` (an id), from the date `until`, or only those mentioning `search`. */
  getHistory(options?: { before?: string; until?: string; search?: string; limit?: number }): Promise<HistoryDay[]>;
  /** Today so far, in the same form as a filed day. */
  getToday(): Promise<HistoryDay>;
  getHistorySignature(historyId: string, truckId: string, orderId: string): Promise<Signature>;
  addOrder(order: NewOrder): Promise<Order>;
  /** Up to 10 orders from an uploaded list; each is added on its own, and the ones that could not be are explained. */
  addOrders(orders: NewOrder[]): Promise<BulkResult>;
  /** Changes an order; the plan follows. */
  updateOrder(id: string, order: NewOrder): Promise<Order>;
  removeOrder(id: string): Promise<void>;
  getTrucks(): Promise<TruckView[]>;
  /** A new sign-in code for the truck's driver, shown once. A phone signed in with the old code is signed out. */
  newDriverCode(truckId: string): Promise<DriverCode>;
  /** The truck's driver can no longer sign in. */
  removeDriverCode(truckId: string): Promise<void>;
  addTruck(truck: NewTruck): Promise<Truck>;
  /** Changes a truck; its name stays. Once it is out with goods, only the driver's name may change. */
  updateTruck(truckId: string, truck: NewTruck): Promise<Truck>;
  setTruckAvailable(id: string, available: boolean): Promise<void>;
  removeTruck(id: string): Promise<void>;
  getPlan(): Promise<Plan>;
  /** A draft plan for a later day from the orders entered for it so far. Not saved; drivers see nothing. */
  previewPlan(day: string): Promise<Plan>;
  /** Plans the day again with the current orders and trucks. What happened so far is filed in the History first. */
  rebuildPlan(): Promise<Plan>;
  /** Move one delivery to another truck or place; refused with the reason if a rule would break. */
  moveStop(move: StopMove): Promise<Plan>;
  getProblems(): Promise<Problem[]>;
  chooseOption(problemId: string, optionId: string): Promise<Problem>;
  getSummary(): Promise<DaySummary>;
  /** The office's own costs (all optional; ₹ amounts show only with all three). */
  getPrices(): Promise<Prices>;
  setPrices(prices: Prices): Promise<Prices>;
  /** Drivers' requests to load, collect or deliver away from the place, today. */
  getPermissions(): Promise<Permission[]>;
  /** Allow or refuse a driver's request; an allowed one is used once, for that stop. */
  decidePermission(id: string, allow: boolean): Promise<Permission>;
  /** The driver asks the office to allow loading ("loading"), collecting or delivering at a stop away from the place. */
  askPermission(truckId: string, stopId: string, reason: string, position: GpsFixOrNull): Promise<Permission>;
  /** The receiver's signature for one delivery. */
  getSignature(truckId: string, orderId: string): Promise<Signature>;
  getDriverRoute(truckId: string): Promise<Route>;
  getDoorEvents(truckId: string): Promise<DoorEvent[]>;
  /** The phone's GPS position, about every 30 seconds. */
  sendPosition(truckId: string, lat: number, lng: number, accuracyM: number): Promise<void>;
}
