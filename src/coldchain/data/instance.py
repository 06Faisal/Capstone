"""Core problem types shared by every layer.

Distances are Euclidean over the instance coordinates and travel time is distance
divided by `speed`, matching the Solomon benchmark convention. When real road data
is available, `Instance.travel` is overwritten with an OSRM matrix and the rest of
the system is unaffected -- that is the whole reason travel times live behind a
method instead of being recomputed inline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Customer:
    """One delivery stop with a perishable load."""

    id: int
    x: float
    y: float
    demand: float
    ready: float
    """Earliest service time, hours from dispatch."""
    due: float
    """Latest service time, hours from dispatch."""
    service: float
    """Service duration, hours."""
    product: str = "leafy_greens"
    priority: float = 0.5
    """Customer-declared order urgency in [0, 1], independent of perishability."""
    dest_id: str = ""
    """Which destination this line belongs to.

    One destination can order several products, and thermally incompatible ones
    must ride on different trucks. Splitting a destination into one Customer per
    product line lets the optimizer do exactly that, while the interface still
    groups them back under one address."""
    dest_name: str = ""
    age_at_load_h: float = 0.0
    """Hours of shelf life already consumed before the truck leaves the depot."""


@dataclass
class Instance:
    """A complete cold-chain routing problem."""

    name: str
    depot: tuple[float, float]
    customers: list[Customer]
    vehicles: int
    capacity: float
    horizon: float
    """Depot closing time, hours."""
    speed: float = 1.0
    """Distance units per hour."""
    lat0: float = 25.2048
    lon0: float = 55.2708
    """Anchor for projecting abstract benchmark coordinates onto a real map."""

    dispatch_hour: float = 6.0
    """Wall-clock hour the shift starts. Real input, not a constant: a 05:00 shift
    finishes before the afternoon heat, a 13:00 shift runs straight through it, and
    the spoilage outcome differs even for an identical route."""

    ambient: list[float] | None = None
    """24 hourly ambient temperatures, from the weather service. None falls back to
    the synthetic diurnal curve so offline runs stay reproducible."""

    real_coords: bool = False
    """True when x and y are already kilometres east and north of the depot.

    Benchmark instances use abstract Solomon coordinates that get projected onto a
    map for display. Operator-entered destinations came *from* the map, so their
    projection must invert exactly or every marker drifts."""

    _dist: np.ndarray | None = field(default=None, repr=False, compare=False)

    @property
    def n(self) -> int:
        return len(self.customers)

    @property
    def points(self) -> list[tuple[float, float]]:
        """Depot first, then customers -- index 0 is the depot everywhere."""
        return [self.depot] + [(c.x, c.y) for c in self.customers]

    @property
    def dist(self) -> np.ndarray:
        """Symmetric distance matrix over `points`, cached."""
        if self._dist is None:
            pts = np.array(self.points, dtype=float)
            diff = pts[:, None, :] - pts[None, :, :]
            self._dist = np.sqrt((diff**2).sum(axis=-1))
        return self._dist

    def travel(self, i: int, j: int, factor: float = 1.0) -> float:
        """Travel time from node i to node j in hours.

        `factor` scales travel time to represent traffic: 1.0 is free-flow, 1.8 is
        a severe jam. Disruptions apply it rather than editing the distance matrix,
        so the geometry stays truthful.
        """
        return float(self.dist[i, j]) / self.speed * factor

    def latlon(self, idx: int) -> tuple[float, float]:
        """Project instance coordinates onto real lat/lon for map display.

        Solomon coordinates are abstract units on a 0-100 plane. Scaling them to
        roughly a 40 km box around the anchor gives a demo map with believable
        city-scale distances without pretending the benchmark is real geography.
        """
        x, y = self.points[idx]
        lon_km_per_deg = 111.320 * math.cos(math.radians(self.lat0))
        if self.real_coords:
            return (self.lat0 + y / 110.574, self.lon0 + x / lon_km_per_deg)
        # Solomon coordinates are abstract units on a 0-100 plane; scaling them to
        # roughly a 40 km box gives believable city-scale distances without
        # pretending the benchmark is real geography
        km_per_unit = 0.4
        return (
            self.lat0 + (y - 50.0) * km_per_unit / 110.574,
            self.lon0 + (x - 50.0) * km_per_unit / lon_km_per_deg,
        )

    def subset(self, ids: list[int], name: str | None = None) -> Instance:
        """A new instance keeping only the named customers.

        Used for incremental re-optimization: freeze completed stops, re-solve the
        rest. Customer ids are preserved so results can be stitched back together.
        """
        keep = [c for c in self.customers if c.id in set(ids)]
        return Instance(
            name=name or f"{self.name}-sub{len(keep)}",
            depot=self.depot,
            customers=keep,
            vehicles=self.vehicles,
            capacity=self.capacity,
            horizon=self.horizon,
            speed=self.speed,
            lat0=self.lat0,
            lon0=self.lon0,
            dispatch_hour=self.dispatch_hour,
            ambient=self.ambient,
            real_coords=self.real_coords,
        )


@dataclass
class Route:
    """One vehicle's ordered stop list, by customer id."""

    vehicle: int
    stops: list[int]

    def __len__(self) -> int:
        return len(self.stops)


@dataclass
class Solution:
    """A full plan plus how it was produced."""

    routes: list[Route]
    solver: str
    runtime_s: float = 0.0
    energy: float | None = None
    """QUBO energy of the raw sample, if the solver was an annealer. Diagnostic
    only -- reported metrics always come from the exact forward pass."""
    repaired: bool = False
    """True if the decoded sample needed feasibility repair."""

    @property
    def served(self) -> list[int]:
        return [c for r in self.routes for c in r.stops]

    @property
    def vehicles_used(self) -> int:
        return sum(1 for r in self.routes if r.stops)
