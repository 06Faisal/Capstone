"""Physical and economic constants.

Every value here is a knob a reviewer may want to check against its source, so they
live in one file rather than scattered as literals through the model code.

Spoilage kinetics use the Q10 rule: a product's quality-loss rate multiplies by Q10
for every 10 degrees C above its reference temperature. Values below are typical
literature ranges for the product classes, not measurements from a specific study --
swap in sourced values before publishing numbers.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ProductClass:
    """Perishability parameters for one category of goods."""

    name: str
    k_ref: float
    """Quality-loss rate constant at T_ref, per hour."""
    t_ref: float
    """Reference temperature for k_ref, degrees C."""
    q10: float
    """Rate multiplier per 10 degrees C rise."""
    shelf_life_h: float
    """Nominal shelf life at T_ref, hours."""
    setpoint: float
    """Target container temperature, degrees C."""
    unit_value: float
    """Economic value per unit of demand, used to price spoilage."""
    temp_min: float = -30.0
    temp_max: float = 30.0
    """Permitted carriage temperature band, degrees C.

    This is the actual regulatory and practical constraint on co-loading, and it is
    not symmetric with spoilage: too cold is a real failure, not a safe margin.
    Bananas and many vegetables suffer chilling injury below about 8 C, and a
    vaccine held below 2 C is destroyed outright. Two products can only share a
    compartment if their bands overlap.
    """

    @property
    def band(self) -> tuple[float, float]:
        return (self.temp_min, self.temp_max)


PRODUCTS = {
    # bands follow common carriage practice: chilled produce 0-8, frozen-adjacent
    # meat -1 to 4, and pharma the narrow 2-8 cold chain that cannot be violated
    # in either direction
    "leafy_greens": ProductClass("leafy_greens", 0.030, 4.0, 3.0, 72.0, 2.0, 8.0, 0.0, 8.0),
    "berries": ProductClass("berries", 0.045, 4.0, 3.2, 48.0, 1.0, 14.0, 0.0, 6.0),
    "bananas": ProductClass("bananas", 0.034, 13.0, 3.0, 96.0, 13.0, 7.0, 12.0, 16.0),
    "dairy": ProductClass("dairy", 0.012, 4.0, 2.5, 240.0, 4.0, 6.0, 0.0, 7.0),
    "meat": ProductClass("meat", 0.020, 2.0, 2.8, 120.0, 0.0, 20.0, -1.0, 4.0),
    "pharma": ProductClass("pharma", 0.008, 5.0, 4.0, 360.0, 5.0, 60.0, 2.0, 8.0),
}

CHILLING_INJURY_RATE = 0.09
"""Quality loss per hour per degree below a product's permitted band.

Cold damage is not spoilage kinetics running backwards -- it is separate physical
injury, so it is modelled as its own term rather than folded into the Q10 rule."""

# --- Container thermal model -------------------------------------------------
# First-order lag toward the refrigeration setpoint, with a step warm-up each time
# the doors open at a stop. No hardware sensors: temperature is simulated, per the
# project's sensor-free framing.

THERMAL_TAU_H = 2.5
"""Time constant of the container pulling back to setpoint, hours."""

DOOR_OPEN_PENALTY_C = 0.6
"""Baseline temperature rise when doors open for a delivery, degrees C.

Floor only. The real rise depends on how hot it is outside -- see
DOOR_OPEN_GAP_FRACTION."""

DOOR_OPEN_GAP_FRACTION = 0.16
"""Share of the box-to-ambient temperature gap admitted per door opening.

This is what makes the dispatch hour a physical decision rather than a label: the
same round run at 05:00 and at 14:00 admits very different amounts of heat at every
stop, so the cargo arrives in different condition."""

REEFER_PULLDOWN_C = 38.0
"""Largest box-to-ambient gap the refrigeration unit can hold against.

Beyond this the unit runs flat out and still loses ground, which is exactly the
condition that makes cold chain hard in hot climates."""

DOOR_OPEN_MINUTES = 6.0
"""How long doors stay open per stop."""

REEFER_FAIL_DRIFT = 0.75
"""Fraction of the gap to ambient the container drifts to when refrigeration fails."""

# --- Urgency scoring ---------------------------------------------------------

URGENCY_WEIGHTS = (0.5, 0.3, 0.2)
"""(projected quality loss, inverse remaining shelf life, order priority)."""

URGENCY_HORIZON_H = 8.0
"""Look-ahead used when projecting quality loss for the urgency score."""

QUALITY_WARNING_FLOOR = 0.85
"""Quality fraction below which a delivered item is considered at risk.

No prior binary acceptability threshold existed in this codebase before the
same-destination thermal relaxation -- `spoilage_rate`/`spoilage_value` are
continuous value-weighted figures, never classified pass/fail. This constant
exists specifically to drive the "deliver within X hours" warning shown when
an item rides off its ideal temperature band because it shares a truck with
an incompatible product at the same destination. 0.85 is a literature-typical
"still sellable" cutoff for the product classes already modelled here, not a
measured value -- swap in a sourced figure before publishing numbers, same
caveat as every other constant in this file.
"""

# --- Economics ---------------------------------------------------------------

COST_PER_DISTANCE = 1.0
"""Currency per unit of travel distance."""

COST_PER_VEHICLE = 50.0
"""Fixed cost of dispatching a vehicle."""

COST_PER_LATE_HOUR = 12.0
"""Penalty per hour of arrival after a customer's time window closes."""

# --- Ambient temperature fallback -------------------------------------------
# Used when no weather API data is available, so results stay reproducible offline.

AMBIENT_MEAN_C = 31.0
AMBIENT_SWING_C = 6.0
AMBIENT_PEAK_HOUR = 15.0
