"""Disruption events: traffic, refrigeration failure, breakdown, extra delay.

Disruptions are data, not control flow. A `Disruption` is passed into the exact
forward simulation and into the optimizer, so a plan can be scored under conditions
different from the ones it was planned for -- which is exactly what "the plan was
optimal until the road closed" means, and what the re-optimization loop responds to.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass
class Disruption:
    """Conditions differing from the free-flow plan."""

    onset_h: float = 0.0
    """Hours after dispatch when the disruption begins."""

    traffic_factor: float = 1.0
    """Global travel-time multiplier once active. 1.0 = free flow."""

    zone_center: tuple[float, float] | None = None
    zone_radius: float = 0.0
    zone_factor: float = 1.0
    """Localised congestion: travel legs touching the zone take `zone_factor` longer."""

    reefer_failed: set[int] = field(default_factory=set)
    """Vehicles whose refrigeration has failed."""

    broken_down: set[int] = field(default_factory=set)
    """Vehicles that cannot continue. Their remaining stops need reassignment."""

    stop_delays: dict[int, float] = field(default_factory=dict)
    """Extra service time in hours, by customer id (loading dock queue, paperwork)."""

    label: str = "none"

    @property
    def active(self) -> bool:
        return (
            self.traffic_factor != 1.0
            or self.zone_factor != 1.0
            or bool(self.reefer_failed)
            or bool(self.broken_down)
            or bool(self.stop_delays)
        )

    def factor_for(
        self, elapsed_h: float, p_from: tuple[float, float], p_to: tuple[float, float]
    ) -> float:
        """Travel-time multiplier for a leg starting at `elapsed_h`."""
        if elapsed_h < self.onset_h:
            return 1.0
        f = self.traffic_factor
        if self.zone_center and self.zone_radius > 0:
            cx, cy = self.zone_center
            for px, py in (p_from, p_to):
                if ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 <= self.zone_radius:
                    f *= self.zone_factor
                    break
        return f

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "onset_h": self.onset_h,
            "traffic_factor": self.traffic_factor,
            "zone_center": list(self.zone_center) if self.zone_center else None,
            "zone_radius": self.zone_radius,
            "zone_factor": self.zone_factor,
            "reefer_failed": sorted(self.reefer_failed),
            "broken_down": sorted(self.broken_down),
            "stop_delays": self.stop_delays,
        }


NONE = Disruption()


def random_disruption(
    instance, seed: int = 0, kind: str | None = None, span_h: float | None = None
) -> Disruption:
    """Generate a plausible disruption.

    `span_h` is how long the round actually takes. Onset is drawn from the first
    half of it, because an event that lands after every truck is already home is
    not a disruption -- it silently produces a no-op and makes the response look
    like it did nothing. Falls back to the shift horizon when the caller does not
    know the round length yet.
    """
    rng = random.Random(seed)
    kind = kind or rng.choice(["traffic", "zone", "reefer", "breakdown", "delays"])
    span = span_h if span_h and span_h > 0.5 else instance.horizon
    onset = round(rng.uniform(0.15, 0.5) * span, 2)

    if kind == "traffic":
        return Disruption(
            onset_h=onset,
            traffic_factor=round(rng.uniform(1.4, 2.1), 2),
            label="city-wide traffic surge",
        )
    if kind == "zone":
        c = rng.choice(instance.customers)
        return Disruption(
            onset_h=onset,
            zone_center=(c.x, c.y),
            zone_radius=round(rng.uniform(15.0, 28.0), 1),
            zone_factor=round(rng.uniform(1.8, 3.0), 2),
            label="road closure near a delivery cluster",
        )
    if kind == "reefer":
        return Disruption(
            onset_h=onset,
            reefer_failed={rng.randrange(instance.vehicles)},
            label="refrigeration unit failure",
        )
    if kind == "breakdown":
        return Disruption(
            onset_h=onset,
            broken_down={rng.randrange(instance.vehicles)},
            label="vehicle breakdown",
        )
    picks = rng.sample(instance.customers, k=min(3, instance.n))
    return Disruption(
        onset_h=onset,
        stop_delays={c.id: round(rng.uniform(0.3, 0.9), 2) for c in picks},
        label="unloading delays at multiple stops",
    )
