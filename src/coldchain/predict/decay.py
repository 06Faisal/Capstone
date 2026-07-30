"""Time-temperature quality decay, and the simulated container thermal model.

No hardware sensors are used anywhere in this project. Internal container
temperature is *simulated* from the refrigeration setpoint, ambient temperature
(weather API, or a fallback diurnal curve), and door-opening events at each stop.

Kinetics follow the Q10 rule, the standard shelf-life relationship for chilled
foods: the rate of quality loss multiplies by `q10` for every 10 degrees C above
the product's reference temperature.

    k(T) = k_ref * q10 ** ((T - T_ref) / 10)

Shelf life ties the rate to a limit. A product held exactly at T_ref reaches end
of life after `shelf_life_h` hours, so the accumulated decay at end of life is

    A_limit = k_ref * shelf_life_h

and remaining quality is the unused fraction of that budget:

    quality = 1 - accumulated / A_limit

Quality is clamped to [0, 1]; zero means spoiled, not negative-value cargo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..config import (
    AMBIENT_MEAN_C,
    CHILLING_INJURY_RATE,
    AMBIENT_PEAK_HOUR,
    AMBIENT_SWING_C,
    DOOR_OPEN_GAP_FRACTION,
    DOOR_OPEN_PENALTY_C,
    PRODUCTS,
    REEFER_FAIL_DRIFT,
    REEFER_PULLDOWN_C,
    THERMAL_TAU_H,
)


def ambient_c(hour_of_day: float, profile: list[float] | None = None) -> float:
    """Ambient temperature at a given hour.

    `profile` is 24 hourly values from the weather API when available. Without it,
    a sinusoidal diurnal curve peaking mid-afternoon keeps offline runs
    deterministic and reproducible.
    """
    h = hour_of_day % 24.0
    if profile:
        lo = int(h) % 24
        hi = (lo + 1) % 24
        frac = h - int(h)
        return profile[lo] * (1 - frac) + profile[hi] * frac
    return AMBIENT_MEAN_C + AMBIENT_SWING_C * math.cos(
        2 * math.pi * (h - AMBIENT_PEAK_HOUR) / 24.0
    )


def rate_k(product: str, temp_c: float) -> float:
    """Total quality-loss rate at `temp_c`, per hour.

    Two separate physical mechanisms, not one curve:

    - Above the product's reference temperature, Q10 spoilage kinetics.
    - Below the product's permitted band, chilling injury. Cold damage is not
      spoilage running backwards; bananas held at 2 C are ruined while staying
      microbiologically fine, and a vaccine frozen below 2 C is destroyed. Modelling
      cold as merely "slower spoilage" would make the optimizer believe the coldest
      truck is always the safest, which is wrong and is exactly the mistake this
      term exists to prevent.
    """
    p = PRODUCTS[product]
    spoilage = p.k_ref * p.q10 ** ((temp_c - p.t_ref) / 10.0)
    chilling = CHILLING_INJURY_RATE * p.k_ref * max(0.0, p.temp_min - temp_c)
    return spoilage + chilling


def compatible(products: list[str]) -> bool:
    """True if these products can legally share one refrigerated compartment."""
    if not products:
        return True
    lo = max(PRODUCTS[p].temp_min for p in products)
    hi = min(PRODUCTS[p].temp_max for p in products)
    return lo <= hi


def thermally_forbidden(product_a: str, dest_a: str, product_b: str, dest_b: str) -> bool:
    """True if these two order lines cannot legally share one compartment.

    Same-destination lines are exempt: they arrive at the same stop at the
    same time, so there is no route-dependent exposure window to bound --
    only a quality-floor question, handled separately as a warning (see
    `hours_until_floor`), not a hard rule. Cross-destination lines still need
    overlapping temperature bands, since each could be exposed to the
    off-setpoint temperature for an unbounded, route-dependent duration.

    A blank `dest_id` (the benchmark generator's default) never exempts --
    only a real, matching destination id does.
    """
    if dest_a and dest_a == dest_b:
        return False
    return not compatible([product_a, product_b])


def compatible_load(cargo: list[tuple[str, str]]) -> bool:
    """True if this whole set of (product, dest_id) order lines can share one truck."""
    return not any(
        thermally_forbidden(cargo[i][0], cargo[i][1], cargo[j][0], cargo[j][1])
        for i in range(len(cargo))
        for j in range(i + 1, len(cargo))
    )


def choose_setpoint(products: list[str], values: list[float] | None = None) -> tuple[float, bool]:
    """Pick one carriage temperature for a mixed load, and say if it is legal.

    A compartment has one thermostat. When the cargo's permitted bands overlap, any
    temperature in the overlap works and the coldest is best, since spoilage slows
    with temperature. When they do not overlap the load should never have been built
    -- but a dispatcher still has to drive it, so the setpoint that minimises
    value-weighted damage is chosen and the violation is reported rather than hidden.

    Returns (setpoint, bands_overlap).
    """
    if not products:
        return 4.0, True

    values = values or [1.0] * len(products)
    lo = max(PRODUCTS[p].temp_min for p in products)
    hi = min(PRODUCTS[p].temp_max for p in products)

    if lo <= hi:
        return lo, True

    # Bands conflict. Every band edge is a candidate; the damage function is
    # piecewise monotonic between them, so the optimum is always at an edge.
    candidates = sorted(
        {PRODUCTS[p].temp_min for p in products} | {PRODUCTS[p].temp_max for p in products}
    )
    best = min(
        candidates,
        key=lambda t: sum(rate_k(p, t) * v for p, v in zip(products, values)),
    )
    return best, False


def decay_limit(product: str) -> float:
    """Accumulated decay corresponding to end of shelf life."""
    p = PRODUCTS[product]
    return p.k_ref * p.shelf_life_h


@dataclass
class Container:
    """Thermal state of one vehicle's refrigerated compartment.

    Temperature relaxes exponentially toward a target with time constant
    `THERMAL_TAU_H`. The target is the setpoint while refrigeration works, and a
    point most of the way to ambient once it fails -- a broken reefer does not
    instantly become an open-air truck, but it gets close.
    """

    temp_c: float
    setpoint_c: float
    reefer_ok: bool = True

    @classmethod
    def start(cls, product: str) -> Container:
        """A container pre-cooled to its product's setpoint before dispatch."""
        sp = PRODUCTS[product].setpoint
        return cls(temp_c=sp, setpoint_c=sp)

    def target(self, ambient: float) -> float:
        """Temperature the box settles toward under current conditions.

        A working unit holds the setpoint, but only while the gap to ambient stays
        within its pull-down capacity; past that it loses whatever it cannot make
        up. A failed unit drifts most of the way to ambient.
        """
        if not self.reefer_ok:
            return self.setpoint_c + REEFER_FAIL_DRIFT * (ambient - self.setpoint_c)
        shortfall = max(0.0, (ambient - self.setpoint_c) - REEFER_PULLDOWN_C)
        return self.setpoint_c + shortfall

    def step(self, dt_h: float, ambient: float) -> None:
        """Advance the thermal state by `dt_h` hours."""
        if dt_h <= 0:
            return
        tgt = self.target(ambient)
        self.temp_c = tgt + (self.temp_c - tgt) * math.exp(-dt_h / THERMAL_TAU_H)

    def open_doors(self, ambient: float) -> None:
        """Step warming from a delivery door opening.

        Warm air displaces cold air, so the rise scales with how much hotter it is
        outside than inside. A midday drop in a hot city costs several times what
        the same drop costs at dawn.
        """
        gap = max(0.0, ambient - self.temp_c)
        self.temp_c += DOOR_OPEN_PENALTY_C + DOOR_OPEN_GAP_FRACTION * gap


def accumulate(
    container: Container,
    product: str,
    start_h: float,
    duration_h: float,
    dispatch_hour: float = 6.0,
    profile: list[float] | None = None,
    step_h: float = 0.1,
) -> float:
    """Integrate quality decay over `duration_h`, advancing the container state.

    Returns accumulated decay in rate-hours. The container is mutated, so a caller
    can walk a whole route leg by leg with one `Container` and the thermal history
    carries across stops -- which is the point: repeated door openings on a long
    route compound.
    """
    if duration_h <= 0:
        return 0.0

    acc = 0.0
    t = 0.0
    while t < duration_h:
        dt = min(step_h, duration_h - t)
        amb = ambient_c(dispatch_hour + start_h + t, profile)
        # rate over the interval uses the midpoint temperature
        before = container.temp_c
        container.step(dt, amb)
        acc += rate_k(product, 0.5 * (before + container.temp_c)) * dt
        t += dt
    return acc


def quality_from(product: str, accumulated: float, age_at_load_h: float = 0.0) -> float:
    """Remaining quality fraction in [0, 1].

    `age_at_load_h` is shelf life already spent before dispatch, charged at the
    product's reference rate -- goods do not arrive at the depot brand new.
    """
    limit = decay_limit(product)
    spent = accumulated + PRODUCTS[product].k_ref * age_at_load_h
    return max(0.0, min(1.0, 1.0 - spent / limit))


def quality_at_constant_temp(product: str, temp_c: float, hours: float, age_at_load_h: float = 0.0) -> float:
    """Closed-form quality after `hours` at a fixed temperature.

    Used for validation against published shelf-life figures and for the fast
    urgency estimate, where simulating a full thermal history would be overkill.
    """
    return quality_from(product, rate_k(product, temp_c) * hours, age_at_load_h)


def hours_until_floor(
    product: str, temp_c: float, floor: float, age_at_load_h: float = 0.0
) -> float | None:
    """Hours at a fixed temperature before quality drops to `floor`.

    Closed-form inverse of `quality_at_constant_temp`: quality declines
    linearly in time at a fixed temperature, so this solves for the hour
    count directly instead of searching.

    Returns `None` when there is no deadline to report -- `rate_k` is zero or
    negative at this temperature, so `floor` is never crossed no matter how
    long the item rides. Returns `0.0` when a deadline exists but has already
    passed: `age_at_load_h` alone spent the quality budget before transit
    even started.
    """
    rate = rate_k(product, temp_c)
    if rate <= 0:
        return None
    limit = decay_limit(product)
    spent_at_load = PRODUCTS[product].k_ref * age_at_load_h
    budget = limit * (1.0 - floor) - spent_at_load
    if budget <= 0:
        return 0.0
    return budget / rate
