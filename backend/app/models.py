"""The shapes of all data. This file is the single source: the frontend's types are generated from it
(`npm run gen:api` in frontend/). Fields are camelCase in JSON and snake_case in Python."""
import datetime as dt
import math
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

from . import config

Unit = Literal["kg", "litres", "crates", "boxes", "packets", "trays", "pieces", "vials", "doses"]
Category = Literal["dairy", "fish and seafood", "meat and poultry", "eggs", "fruit (chill-safe)", "fruit (keep cool, not cold)",
                   "vegetables and greens", "frozen food", "vaccines and medicines", "other"]
TruckType = Literal["chilled", "cool", "frozen"]
Freshness = Literal["Good", "OK", "Watch"]
ProblemKind = Literal["breakdown", "cooling", "traffic", "cannot-deliver", "other"]
StopKind = Literal["drop", "collect"]  # drop: hand goods over at the shop; collect: take them on at another address first
LatLng = tuple[float, float]

# ---------------- Limits on what may be typed in. Everything that reaches the planner has passed these.
# Text is trimmed; names may not be empty or contain line breaks and other control characters.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$")]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")]
# A truck name appears in links and on the map, so it is kept to letters, digits, spaces, dots, dashes and underscores.
TruckId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,19}$")]
ClockTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Temperature = Annotated[float, Field(ge=config.MIN_TEMP_C, le=config.MAX_TEMP_C, allow_inf_nan=False)]
HalfLife = Annotated[float, Field(ge=config.MIN_HALF_LIFE_HOURS, le=config.MAX_HALF_LIFE_HOURS, allow_inf_nan=False)]
Quantity = Annotated[float, Field(gt=0, le=config.MAX_QUANTITY, allow_inf_nan=False)]
# An id the server made up itself (orders, problems, options).
Key = Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]


def _from_shelf_life(data):
    """Records saved before half-lives were used hold `shelfLifeHours`: the time to fall to 70% freshness.
    The same product halves in ln 2 / ln(1/0.7) ≈ 1.94 times that long."""
    if isinstance(data, dict) and "shelfLifeHours" in data and "halfLifeHours" not in data and "half_life_hours" not in data:
        data = dict(data)
        old = data.pop("shelfLifeHours")
        if isinstance(old, (int, float)):
            data["halfLifeHours"] = min(config.MAX_HALF_LIFE_HOURS, round(old * math.log(2) / math.log(1 / config.ACCEPT_QUALITY)))
    return data


def _check_temperatures(low: float, high: float) -> None:
    if low > high:
        raise ValueError("The lowest storage temperature is above the highest")


class Model(BaseModel):
    # Responses always carry every field, so fields with defaults are marked required in what the server sends.
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, json_schema_serialization_defaults_required=True)


# ---------------- Products and checks
class Traits(Model):
    """What a product does to others and what harms it. The keep-apart rules follow from these (catalogue.conflicts)."""
    strong_odour: bool = False  # gives off a strong smell (fish, onions, durian)
    absorbs_odour: bool = False  # picks up smells (milk, butter, eggs, ice cream)
    ethylene_producer: bool = False  # ripening gas (apples, bananas, mangoes)
    ethylene_sensitive: bool = False  # spoiled by ripening gas (leafy greens)
    raw_meat_or_fish: bool = False
    ready_to_eat: bool = False  # eaten without cooking, so must not touch raw meat or fish
    medicine: bool = False  # vaccines and medicines travel apart from food


TraitSource = Literal["list", "ai", "default", "entered"]


class TraitsSuggestion(Traits):
    source: TraitSource  # ai: suggested by Gemini; default: from the kind of product, when AI is not set up or not reachable


class TraitsQuestion(Model):
    name: Name
    category: Category


class Product(Traits):
    name: Name
    category: Category
    storage_min_c: Temperature
    storage_max_c: Temperature
    half_life_hours: HalfLife
    default_unit: Unit
    traits_source: TraitSource = "entered"

    _old_records = model_validator(mode="before")(_from_shelf_life)

    @model_validator(mode="after")
    def _temperatures(self):
        _check_temperatures(self.storage_min_c, self.storage_max_c)
        return self


class CheckItem(Model):
    """A line of the order form while it is being typed, so the two temperatures may still be the wrong way round."""
    product: Name
    category: Category
    storage_min_c: Temperature
    storage_max_c: Temperature
    traits: Optional[Traits] = None  # for a product not in the list yet: the properties shown in the form


class KeepApart(Model):
    product: str
    reason: str


class CheckLine(Model):
    truck_type: Optional[TruckType]
    keep_apart: list[KeepApart]
    problem: Optional[str] = None  # e.g. no truck can be set within its storage range


class CheckResult(Model):
    lines: list[CheckLine]
    clashes: list[str]


class Option(Model):
    id: str
    label: str


class Prices(Model):
    """What the office's own costs are, if it wants money shown. Every field is optional: without all three the app shows
    km, minutes late and freshness lost, and no ₹ amounts. Entered prices also steer the planner."""
    per_km: Optional[float] = Field(None, ge=0, le=100_000, allow_inf_nan=False)  # running a truck: ₹ per km
    per_late_minute: Optional[float] = Field(None, ge=0, le=100_000, allow_inf_nan=False)  # ₹ per minute a delivery is late
    per_crate: Optional[float] = Field(None, ge=0, le=10_000_000, allow_inf_nan=False)  # what one crate of goods is worth, ₹


class Meta(Model):
    units: list[Unit]
    categories: list[Category]
    truck_types: list[Option]
    depot_name: str
    date: str
    dispatch_time: str  # when the trucks may leave the depot, e.g. "06:00"
    day_starts_at: str  # when the operating day changes, e.g. "04:00": a night shift up to then belongs to the day before


# ---------------- Orders and trucks
class OrderItem(Model):
    product: Name
    category: Category
    quantity: Quantity
    unit: Unit
    half_life_hours: HalfLife
    storage_min_c: Temperature
    storage_max_c: Temperature
    source: Literal["list", "entered"] = "entered"

    _old_records = model_validator(mode="before")(_from_shelf_life)

    @model_validator(mode="after")
    def _temperatures(self):
        _check_temperatures(self.storage_min_c, self.storage_max_c)
        return self


def _day_minute(hhmm: str) -> int:
    """Minutes into the operating day (as planner.minute_of): 23:00 comes before 01:30 on a night shift."""
    minute = int(hhmm[:2]) * 60 + int(hhmm[3:5])
    return minute + 24 * 60 if minute < config.DAY_START_MINUTE else minute


class NewOrder(Model):
    shop: Name
    pickup: Address
    drop: Address
    items: list[OrderItem] = Field(min_length=1, max_length=config.MAX_ITEMS_PER_ORDER)
    deliver_from: ClockTime
    deliver_until: ClockTime
    packed_on: dt.date
    deliver_anyway: bool = False  # deliver even if some goods have already lost more freshness than shops accept
    # When the goods may be collected at the pick-up address (its opening hours), when they are not at a depot. Either may be left out.
    collect_from: Optional[ClockTime] = None
    collect_until: Optional[ClockTime] = None
    # The operating day it is delivered on. Left out: today. A later day waits and is planned on that day; one from an
    # earlier day that was not delivered then is carried over and planned today.
    deliver_on: Optional[dt.date] = None

    @model_validator(mode="after")
    def _times(self):
        if _day_minute(self.deliver_from) >= _day_minute(self.deliver_until):
            raise ValueError(f"Delivery must start before it ends. A window may run past midnight (22:00 to 02:00), but not past {config.DAY_STARTS_AT}, when the next day starts.")
        if self.collect_from and self.collect_until and _day_minute(self.collect_from) >= _day_minute(self.collect_until):
            raise ValueError("Collection must start before it ends")
        if self.collect_from and _day_minute(self.collect_from) >= _day_minute(self.deliver_until):
            raise ValueError("The goods can only be collected after the delivery has to be made; check the collection time")
        if not dt.date(2000, 1, 1) <= self.packed_on <= dt.date(2100, 1, 1):
            raise ValueError("The packing date is not a real date")
        if self.deliver_on and not dt.date(2000, 1, 1) <= self.deliver_on <= dt.date(2100, 1, 1):
            raise ValueError("The delivery date is not a real date")
        if self.deliver_on and self.packed_on > self.deliver_on:
            raise ValueError("The goods must be packed on or before the day they are delivered")
        names = [it.product.lower() for it in self.items]
        if len(names) != len(set(names)):
            raise ValueError("The same product is listed twice in this delivery; add the quantities together")
        return self


class BulkResult(Model):
    added: int
    problems: list[str]  # one sentence per order that was not added


class Order(NewOrder):
    id: str
    position: Optional[LatLng] = None
    # Where the goods are collected, when not at a depot (then a truck collects them first and drops them after). None: from a depot.
    pickup_position: Optional[LatLng] = None
    pickup_found: bool = True  # False when the pick-up address could not be found on the map


class NewTruck(Model):
    id: TruckId
    type: TruckType
    capacity: float = Field(ge=1, le=config.MAX_TRUCK_CAPACITY, allow_inf_nan=False)
    driver: Name
    spare: bool = False  # kept at its depot; used only when another truck has a problem
    base: Optional[Address] = None  # the depot it starts and ends its day at, when not the main depot


class Truck(NewTruck):
    role: str
    available_today: bool = True
    base_position: Optional[LatLng] = None  # where `base` is; None: the main depot (or `base` was not found, see role)


class Availability(Model):
    available: bool


# ---------------- Plan
class StopItem(Model):
    name: str
    quantity: float
    unit: Unit
    where_in_truck: str


class Stop(Model):
    number: int
    stop_id: str  # the order's id for a drop; "<order id>-collect" for collecting it first
    kind: StopKind
    order_id: str
    shop: str
    area: str
    address: str
    position: LatLng
    items: list[StopItem]
    window_from: str
    window_until: str
    eta: str
    freshness: Freshness
    status: Literal["done", "next", "waiting", "later"]
    delivered_at: Optional[str] = None
    door_minutes: Optional[int] = None
    received_by: Optional[str] = None
    signed: bool = False  # the receiver signed on the driver's phone (GET /signatures/{truck}/{order})
    late: bool  # arrives (or arrived) after the shop's delivery time
    risk: float  # exposure score: share of freshness expected to be lost on the road
    risky: bool  # risk at or above the limit, and not delivered yet


class GpsFix(Model):
    """Where the driver's phone is, from its GPS."""
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)
    accuracy_m: float = Field(default=0, ge=0, le=100_000, allow_inf_nan=False)


class Gps(Model):
    """The last position the driver's phone sent."""
    time: str
    minute: float
    position: LatLng
    accuracy_m: float
    fresh: bool  # sent within the last few minutes, so the map shows it instead of the estimate


class Reading(Model):
    """A truck temperature the driver read off the display."""
    time: str
    temp_c: float
    too_warm: bool


class Route(Model):
    truck_id: str
    truck_type: TruckType
    driver: str
    color: str
    status: Literal["On time", "Running late", "Broken down", "Cooling failed"]
    cargo_temp: float
    set_temp: float  # what the truck is set to for the goods on board
    max_temp: float  # a reading above this is too warm for the goods on board
    km: float
    loaded_crates: float
    capacity: float
    driven: list[LatLng]
    remaining: list[LatLng]
    loaded_at: Optional[str] = None  # when the driver finished loading at the depot; None until then
    needs_loading: bool = True  # False when nothing is loaded at the depot: a spare truck taking cargo over, or only goods collected on the way
    base: str  # the depot it starts and ends at
    position: LatLng  # the phone's GPS position when fresh, otherwise where the truck should be by the plan
    gps: Optional[Gps] = None
    stops: list[Stop]
    readings: list[Reading]
    load_position: Optional[LatLng] = None  # where the truck is loaded (its depot)
    arrive_within_m: float = 0  # the phone must be this close to a place to load, collect or deliver there (0: not checked)
    permissions: list["Permission"] = []  # this truck's requests to work away from the place, today
    door_effect: list["DoorEffect"] = []  # what open doors at the next stop would cost the other goods on board


class DoorEffect(Model):
    """If the doors stay open this long, the goods still on board for later stops lose up to this much freshness."""
    minutes: int
    lost_pct: float
    product: str  # the product that loses most (e.g. "Spinach (palak) for Green Basket")


class Conditions(Model):
    """What the plan's travel times and outside temperatures are based on right now."""
    traffic: Literal["live", "typical"]  # live: measured by Google today; typical: the usual slowdown for the hour
    weather: Literal["forecast", "typical"]  # forecast: today's hourly forecast; typical: a usual day this month
    outside_now_c: float
    outside_high_c: float


class Depot(Model):
    name: str
    position: LatLng


class StaleGoods(Model):
    """Goods that have already lost more freshness than shops accept, before the truck even leaves."""
    order_id: str
    shop: str
    product: str
    freshness: float  # share left at dispatch, 0 to 1
    planned: bool  # True when the office chose to deliver it anyway


class Plan(Model):
    conditions: Conditions
    date: str
    depot_name: str
    depot: LatLng
    bases: list["Depot"]  # every depot trucks start from today, for the map
    estimated_cost: Optional[float] = None  # ₹, only when the office entered its prices
    total_km: float
    late_minutes: int = 0  # all deliveries together, as planned now
    freshness_lost_pct: float = 0  # share of the goods' value lost to lower freshness on the way
    checks: list[str]
    unplanned: list[str]
    stale: list[StaleGoods]
    outdated: bool = False  # orders or trucks changed after the day started; the office decides when to re-plan
    routes: list[Route]


# ---------------- Problems and the day
class Effect(Model):
    place: str
    product: str
    closes: str
    eta: str
    late: bool
    freshness: Freshness


class ProblemOption(Model):
    id: str
    name: str
    description: str
    estimated_cost: Optional[float] = None  # ₹ for the rest of the day, only when the office entered its prices
    freshness_lost_pct: float = 0  # all trucks, rest of the day
    on_time: str
    total_delay: str
    extra_km: float
    recommended: bool
    note: str
    effects: list[Effect]


class Problem(Model):
    id: str
    truck_id: str
    kind: ProblemKind
    title: str
    summary: str
    raised_at: str
    options: list[ProblemOption]
    chosen_option_id: Optional[str] = None


class ProblemReport(Model):
    kind: ProblemKind
    note: str = Field(default="", max_length=500)
    at: Optional[ClockTime] = None


class Choice(Model):
    option_id: str = Field(min_length=1, max_length=40)


class DoorEvent(Model):
    place: str
    time: str
    detail: str
    minutes: int


class SummaryEvent(Model):
    time: str
    title: str
    detail: str


class TruckLine(Model):
    id: str
    text: str


class DaySummary(Model):
    delivered: str
    on_time: str
    fresh: str
    cost: Optional[float] = None  # ₹, only when the office entered its prices
    cost_note: str
    km: float = 0
    late_minutes: int = 0
    freshness_lost_pct: float = 0
    events: list[SummaryEvent]
    trucks: list[TruckLine]


class HistoryDelivery(Model):
    order_id: str
    shop: str
    address: str
    truck_id: str
    driver: str
    time: str
    window: str
    late: bool
    lines: list["DeliveredLine"]
    received_by: str
    damaged: bool
    signed: bool


class MissedDelivery(Model):
    """A delivery that was planned but not made on that day (or before the day was planned again)."""
    order_id: str
    shop: str
    address: str
    truck_id: str
    driver: str
    window: str
    products: list[str]


class HistoryProblem(Model):
    time: str
    title: str
    outcome: str


class TruckLog(Model):
    """A truck's temperature readings for the day, with what it was set to and the most its goods accepted (for audits)."""
    truck_id: str
    driver: str
    set_temp: float
    max_temp: float
    readings: list[Reading]


class HistoryDay(Model):
    """One finished day (or the part of a day before it was planned again), kept after the day's records are cleared."""
    id: str
    date: str
    label: str
    delivered: list[HistoryDelivery]
    not_delivered: list[str]  # one line per delivery, kept for days filed before `missed` existed
    missed: list[MissedDelivery] = []  # the same, one row each, for the History table
    problems: list[HistoryProblem]
    km: float
    cost: Optional[float] = None  # ₹, only when the office entered its prices
    temperatures: list[TruckLog] = []  # every reading the drivers entered, per truck (empty for days filed before)


class TruckView(Truck):
    """A truck as the Trucks screen shows it."""
    driver_sign_in: bool = False  # its driver has a sign-in code (or a phone the office allowed)
    code_waiting_until: Optional[str] = None  # a code not used yet works until then (HH:MM)


class OrderView(Order):
    """An order as the Orders screen shows it: with where it is today."""
    delivered_at: Optional[str] = None  # every part of it was delivered (time of the last part)
    truck_ids: list[str] = []
    due: bool = True  # to be delivered today (its day, or carried over from an earlier day); False: waits for a later day
    carried_over: bool = False  # its day has passed without it being delivered, so it is planned today


class DeliveredLine(Model):
    name: Name
    delivered: float = Field(ge=0, le=config.MAX_QUANTITY, allow_inf_nan=False)
    expected: float = Field(ge=0, le=config.MAX_QUANTITY, allow_inf_nan=False)
    unit: Unit


class DeliveryRecord(Model):
    truck_id: TruckId
    at: Optional[ClockTime] = None  # when it happened on the phone, if it was sent later (no signal); see Service._when
    # The stop (see Stop.stop_id), not its number: the office may change the stop order while the driver is unloading.
    stop_id: Key
    door_seconds: int = Field(ge=0, le=config.MAX_DOOR_SECONDS)
    delivered: list[DeliveredLine] = Field(max_length=config.MAX_ITEMS_PER_ORDER)
    received_by: Name
    damaged: bool = False
    # The receiver's signature, drawn on the driver's phone: a PNG image as a data URL (at most about 150 KB).
    signature: Annotated[str, StringConstraints(max_length=200_000, pattern=r"^data:image/png;base64,[A-Za-z0-9+/]+={0,2}$")]
    position: Optional[GpsFix] = None  # where the phone was when the driver confirmed (see Service._check_place)


class Signature(Model):
    shop: str
    received_by: str
    time: str
    image: str  # data:image/png;base64,...


class TemperatureRecord(Model):
    temp_c: Temperature
    at: Optional[ClockTime] = None


class TemperatureResult(Model):
    too_warm: bool
    problem: Optional[Problem] = None  # raised when the reading is too warm and no cooling problem is open yet


class StopMove(Model):
    """The office moves one delivery to another place in the plan: another truck, or another place in the same truck's order."""
    from_truck: TruckId
    stop_id: Key  # which stop (Stop.stop_id); a stop number could point at another one if the list changed meanwhile
    to_truck: TruckId
    to_position: int = Field(ge=1, le=1000)  # place in the target truck's list of stops, 1 = first


class LoadingRecord(Model):
    door_seconds: int = Field(ge=0, le=config.MAX_DOOR_SECONDS)
    stops_loaded: int = Field(ge=0, le=config.MAX_ORDERS)
    at: Optional[ClockTime] = None
    position: Optional[GpsFix] = None  # where the phone was when loading was confirmed (see Service._check_place)


# ---------------- Working away from the place
PermissionAction = Literal["load", "collect", "deliver"]


class Permission(Model):
    """A driver asks to load, collect or deliver although the phone does not show them at the place (GPS off or wrong,
    the shop's address on the map is off, the goods were handed over down the road). The office allows or refuses it.
    An allowed request is used once: for that one stop, today."""
    id: str
    truck_id: str
    stop_id: str  # the stop (Stop.stop_id), or "loading" for loading at the depot
    place: str  # the shop or depot, as the screens name it
    action: PermissionAction
    reason: str
    distance_m: Optional[int] = None  # how far from the place the phone was when the driver asked; None: no position
    asked_at: str
    status: Literal["waiting", "allowed", "refused"] = "waiting"
    decided_at: Optional[str] = None
    decided_by: Optional[str] = None
    used: bool = False


class PermissionAsk(Model):
    stop_id: Key
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300, pattern=r"^[^\x00-\x08\x0b-\x1f\x7f]+$")]
    position: Optional[GpsFix] = None


class PermissionDecision(Model):
    allow: bool


# ---------------- Signing in
# A person's sign-in name: lower case letters, digits, dots, dashes and underscores (stored and compared in lower case).
Username = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$")]
# A new password: long enough that guessing from many addresses is hopeless (the limit per address stops the rest).
NewPassword = Annotated[str, StringConstraints(min_length=config.MIN_PASSWORD_LENGTH, max_length=200)]
# admin: everything, including people's accounts and the activity log; dispatcher: the day's work; viewer: may only look.
Access = Literal["admin", "dispatcher", "viewer"]


class Login(Model):
    # Empty, or "owner": the site's own password (APP_PASSWORD), which is always an admin. Otherwise a person's account.
    username: str = Field(default="", max_length=40)
    password: str = Field(min_length=1, max_length=200)


class NewUser(Model):
    username: Username
    name: Name
    access: Access
    password: NewPassword  # a first password; the person changes it under Account after signing in


class UserChange(Model):
    name: Name
    access: Access
    disabled: bool = False  # can no longer sign in; signed out at once


class PasswordReset(Model):
    password: NewPassword


class PasswordChange(Model):
    current: str = Field(min_length=1, max_length=200)
    new: NewPassword


class UserRecord(Model):
    """Stored per person. Only a salted scrypt hash of the password is kept. A new version signs every device out."""
    username: str
    name: str
    access: Access
    disabled: bool = False
    salt: str
    hash: str
    version: str
    created_at: str
    created_by: str
    last_sign_in: Optional[str] = None


class User(Model):
    """A person's account as the Users screen shows it (never the password hash)."""
    username: str
    name: str
    access: Access
    disabled: bool
    created_at: str
    created_by: str
    last_sign_in: Optional[str]
    owner: bool = False  # the site's own account (APP_PASSWORD): always there, cannot be changed here


class Revoked(Model):
    """A sign-in ended on the server (signing out): its cookie is refused even if someone kept a copy."""
    at: str


class SignInAlert(Model):
    """Refused sign-ins in the last 24 hours, for the warning admins see."""
    refused: int
    alert: bool  # at or above REFUSED_SIGN_IN_ALERT
    latest: Optional[str] = None  # when the last one was


class OwnerAccess(Model):
    """The owner's sign-in version, so "sign out everywhere" works for the site's own password too."""
    version: str


class AuditEntry(Model):
    """One change, sign-in or refused sign-in: who, when and what. Kept for AUDIT_KEEP_DAYS."""
    time: str  # ISO date and time, India
    actor: str  # username, "driver:<truck>" or the name typed at a refused sign-in
    actor_name: str
    action: str
    detail: str
    address: str = ""  # where the request came from


class DriverLogin(Model):
    """A driver signs in with their truck's number and the code the office gave them."""
    truck_id: str = Field(min_length=1, max_length=40)
    code: str = Field(min_length=1, max_length=40)


class DriverCode(Model):
    """A new sign-in code for a truck's driver. Shown once: only a salted hash of it is kept. It works once, until `runs_out_at`."""
    truck_id: str
    code: str
    runs_out_at: str = ""  # HH:MM


class SignInAsk(Model):
    """A driver's phone asks the office to be signed in as a truck's driver: no code to type."""
    truck_id: str = Field(min_length=1, max_length=40)


class SignInTicket(Model):
    """What the asking phone keeps: it shows `number` (the office sees it too) and uses `secret` to collect the answer."""
    id: str
    secret: str
    truck_id: str
    number: str
    seconds_left: int


class SignInWait(Model):
    secret: str = Field(min_length=10, max_length=100)


class SignInAnswer(Model):
    status: Literal["waiting", "allowed", "refused", "expired"]
    message: str = ""


class SignInRequest(Model):
    """Stored: a phone asking to sign in as a truck's driver, until the office answers or it runs out."""
    id: str
    truck_id: str
    secret_hash: str
    number: str
    asked_at: float  # seconds since 1970
    device: str = ""
    status: Literal["waiting", "allowed", "refused", "used"] = "waiting"
    decided_by: Optional[str] = None


class SignInRequestView(Model):
    """A phone asking to sign in, as the office sees it."""
    id: str
    truck_id: str
    driver: str
    number: str
    asked_at: str  # HH:MM
    device: str
    seconds_left: int
    others_asking: int = 0  # other phones asking for the same truck right now: check the number with the driver


class DriverAccess(Model):
    """Stored per truck: what its driver's code must match. A new code gets a new version, which signs the old phone out."""
    salt: str
    hash: str
    version: str
    created_at: str
    expires: Optional[float] = None  # the code stops working then (seconds since 1970); None: codes from before this rule
    used: bool = False  # a code works once; the phone it signed in stays signed in


class Session(Model):
    signed_in: bool
    required: bool  # False only on a developer's own computer with no password set
    role: Optional[Literal["office", "driver"]] = None  # office: an office account; driver: only their own truck
    truck_id: Optional[str] = None  # a driver's truck
    username: Optional[str] = None  # an office account's sign-in name ("owner" for the site's own password)
    name: Optional[str] = None
    access: Optional[Access] = None  # what an office account may do


Route.model_rebuild()  # Route names Permission, which is defined after it
