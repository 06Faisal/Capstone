"""The shapes of all data. This file is the single source: the frontend's types are generated from it
(`npm run gen:api` in frontend/). Fields are camelCase in JSON and snake_case in Python."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Unit = Literal["kg", "litres", "crates", "boxes", "packets", "trays", "pieces", "vials", "doses"]
Category = Literal["dairy", "fish and seafood", "meat and poultry", "eggs", "fruit (chill-safe)", "fruit (keep cool, not cold)",
                   "vegetables and greens", "frozen food", "vaccines and medicines", "other"]
TruckType = Literal["chilled", "cool", "frozen"]
Freshness = Literal["Good", "OK", "Watch"]
ProblemKind = Literal["breakdown", "cooling", "traffic", "cannot-deliver", "other"]
LatLng = tuple[float, float]


class Model(BaseModel):
    # Responses always carry every field, so fields with defaults are marked required in what the server sends.
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, json_schema_serialization_defaults_required=True)


# ---------------- Products and checks
class Product(Model):
    name: str
    category: Category
    storage_min_c: float
    storage_max_c: float
    shelf_life_hours: float = Field(gt=0)
    default_unit: Unit
    ethylene_producer: bool = False
    ethylene_sensitive: bool = False


class CheckItem(Model):
    product: str
    category: Category
    storage_min_c: float
    storage_max_c: float


class KeepApart(Model):
    product: str
    reason: str


class CheckLine(Model):
    truck_type: Optional[TruckType]
    keep_apart: list[KeepApart]


class CheckResult(Model):
    lines: list[CheckLine]
    clashes: list[str]


class Option(Model):
    id: str
    label: str


class Meta(Model):
    units: list[Unit]
    categories: list[Category]
    truck_types: list[Option]
    depot_name: str
    date: str


# ---------------- Orders and trucks
class OrderItem(Model):
    product: str
    category: Category
    quantity: float = Field(gt=0)
    unit: Unit
    shelf_life_hours: float = Field(gt=0)
    storage_min_c: float
    storage_max_c: float
    source: Literal["list", "entered"] = "entered"


class NewOrder(Model):
    shop: str = Field(min_length=1)
    pickup: str
    drop: str = Field(min_length=1)
    items: list[OrderItem] = Field(min_length=1)
    deliver_from: str = Field(pattern=r"^\d{2}:\d{2}$")
    deliver_until: str = Field(pattern=r"^\d{2}:\d{2}$")
    packed_on: str


class Order(NewOrder):
    id: str
    position: Optional[LatLng] = None


class NewTruck(Model):
    id: str = Field(min_length=1)
    type: TruckType
    capacity: float = Field(gt=0)
    driver: str
    spare: bool = False  # kept at the depot; used only when another truck has a problem


class Truck(NewTruck):
    role: str
    available_today: bool = True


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


class Route(Model):
    truck_id: str
    truck_type: TruckType
    driver: str
    color: str
    status: Literal["On time", "Running late", "Broken down", "Cooling failed"]
    cargo_temp: float
    set_temp: float
    km: float
    loaded_crates: float
    capacity: float
    driven: list[LatLng]
    remaining: list[LatLng]
    position: LatLng
    stops: list[Stop]


class Plan(Model):
    date: str
    depot_name: str
    depot: LatLng
    estimated_cost: float
    total_km: float
    checks: list[str]
    unplanned: list[str]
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
    estimated_cost: float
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
    note: str = ""


class Choice(Model):
    option_id: str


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
    cost: float
    cost_note: str
    events: list[SummaryEvent]
    trucks: list[TruckLine]


class DeliveredLine(Model):
    name: str
    delivered: float
    expected: float
    unit: Unit


class DeliveryRecord(Model):
    truck_id: str
    stop_number: int
    door_seconds: int = Field(ge=0)
    delivered: list[DeliveredLine]
    received_by: str
    damaged: bool = False


class LoadingRecord(Model):
    door_seconds: int = Field(ge=0)
    stops_loaded: int = Field(ge=0)
