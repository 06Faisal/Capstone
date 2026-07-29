"""Build an Instance from a dispatcher's own order book.

The benchmark path (`solomon.py`) generates abstract instances for measurement. This
path takes what an operator actually types: a depot address, a fleet, and a list of
destinations each ordering one or more products in real quantities.

Two translations matter:

1. **Real coordinates.** Destinations arrive as latitude and longitude. They are
   projected to a local plane in kilometres centred on the depot, so distances and
   travel times come out in units a person recognises. Over a city-sized area the
   flat-earth approximation is worth a fraction of a percent, far below the error in
   any travel-time estimate.

2. **One line per product.** A destination ordering bananas and frozen fish needs two
   trucks, because those cannot share a compartment. Splitting each destination into
   one Customer per product line lets the optimizer route them separately while the
   interface still shows one address.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..config import PRODUCTS, ProductClass
from .instance import Customer, Instance

EARTH_KM_PER_DEG = 111.32
DEFAULT_SPEED_KMH = 34.0
"""Average urban delivery speed including stops in traffic, kilometres per hour."""

SERVICE_MIN_PER_PALLET = 1.2
SERVICE_BASE_MIN = 8.0
"""Unloading time: a fixed handling cost per stop, plus time per pallet."""


@dataclass
class OrderLine:
    """One product in one destination's order."""

    product: str
    quantity: float
    priority: float = 0.5
    age_at_load_h: float = 0.0


@dataclass
class Destination:
    """A delivery address and everything it ordered."""

    id: str
    name: str
    lat: float
    lon: float
    lines: list[OrderLine] = field(default_factory=list)
    window_open: float | None = None
    """Hours after dispatch. None means 'any time during the shift'."""
    window_close: float | None = None


def register_products(custom: list[dict]) -> list[str]:
    """Add operator-defined products to the catalogue for this process.

    A depot carries what it carries; the built-in list cannot anticipate durian or
    fresh tuna. Custom entries need the same physical parameters as the built-ins,
    because the spoilage model has no way to guess them.
    """
    added = []
    for spec in custom:
        key = spec["key"]
        PRODUCTS[key] = ProductClass(
            name=key,
            k_ref=float(spec["k_ref"]),
            t_ref=float(spec["t_ref"]),
            q10=float(spec.get("q10", 3.0)),
            shelf_life_h=float(spec["shelf_life_h"]),
            setpoint=float(spec["setpoint"]),
            unit_value=float(spec["unit_value"]),
            temp_min=float(spec["temp_min"]),
            temp_max=float(spec["temp_max"]),
        )
        added.append(key)
    return added


def build_instance(
    depot: tuple[float, float],
    destinations: list[Destination],
    trucks: int,
    pallets_per_truck: float,
    shift_start: float = 6.0,
    shift_hours: float = 10.0,
    speed_kmh: float = DEFAULT_SPEED_KMH,
    ambient: list[float] | None = None,
    name: str = "shift",
) -> Instance:
    """Turn an order book into a routing problem."""
    lat0, lon0 = depot
    lon_km_per_deg = EARTH_KM_PER_DEG * math.cos(math.radians(lat0))

    def to_km(lat: float, lon: float) -> tuple[float, float]:
        return ((lon - lon0) * lon_km_per_deg, (lat - lat0) * EARTH_KM_PER_DEG)

    customers: list[Customer] = []
    next_id = 1

    for dest in destinations:
        x, y = to_km(dest.lat, dest.lon)
        reach_h = math.hypot(x, y) / speed_kmh

        for line in dest.lines:
            if line.quantity <= 0:
                continue

            service_h = (SERVICE_BASE_MIN + SERVICE_MIN_PER_PALLET * line.quantity) / 60.0

            # A window that closes before the truck could physically arrive is not a
            # constraint, it is a typo. Widening it is better than silently planning
            # a route that cannot succeed.
            open_h = dest.window_open if dest.window_open is not None else 0.0
            close_h = (
                dest.window_close
                if dest.window_close is not None
                else shift_hours - reach_h - service_h
            )
            open_h = max(0.0, min(open_h, shift_hours - 0.25))
            close_h = max(open_h + 0.25, min(close_h, shift_hours))

            customers.append(
                Customer(
                    id=next_id,
                    x=round(x, 4),
                    y=round(y, 4),
                    demand=float(line.quantity),
                    ready=round(open_h, 3),
                    due=round(close_h, 3),
                    service=round(service_h, 4),
                    product=line.product,
                    priority=float(line.priority),
                    dest_id=dest.id,
                    dest_name=dest.name,
                    age_at_load_h=float(line.age_at_load_h),
                )
            )
            next_id += 1

    inst = Instance(
        name=name,
        depot=(0.0, 0.0),
        customers=customers,
        vehicles=trucks,
        capacity=pallets_per_truck,
        horizon=shift_hours,
        speed=speed_kmh,
        lat0=lat0,
        lon0=lon0,
        dispatch_hour=shift_start,
        ambient=ambient,
        real_coords=True,
    )
    return inst


def catalogue() -> list[dict]:
    """The product catalogue as the interface needs it."""
    return [
        {
            "key": key,
            "label": key.replace("_", " "),
            "temp_min": p.temp_min,
            "temp_max": p.temp_max,
            "setpoint": p.setpoint,
            "shelf_life_h": p.shelf_life_h,
            "unit_value": p.unit_value,
            "q10": p.q10,
            "k_ref": p.k_ref,
            "t_ref": p.t_ref,
        }
        for key, p in PRODUCTS.items()
    ]


def compatibility_matrix() -> dict[str, list[str]]:
    """Which products can share a compartment with which.

    Precomputed so the interface can warn while the operator is still typing the
    order, rather than after a plan comes back with a violation.
    """
    keys = list(PRODUCTS)
    out: dict[str, list[str]] = {}
    for a in keys:
        pa = PRODUCTS[a]
        out[a] = [
            b
            for b in keys
            if max(pa.temp_min, PRODUCTS[b].temp_min) <= min(pa.temp_max, PRODUCTS[b].temp_max)
        ]
    return out
