"""Urgency scoring: how much it costs to serve a shipment late.

This is the value the QUBO multiplies by expected elapsed time, so it is the single
number through which spoilage risk enters the optimizer. It combines three things a
dispatcher actually weighs:

1. Projected quality loss over the planning horizon -- perishability under the
   forecast ambient temperature, not a static product ranking.
2. Remaining shelf life -- a crate with four hours left outranks one with forty.
3. Declared order priority -- a pharmacy delivery can outrank produce regardless
   of kinetics.

Scores are normalised to [0, 1] across the instance so penalty weights in the QUBO
stay comparable between instances of different product mixes.
"""

from __future__ import annotations

from ..config import PRODUCTS, URGENCY_HORIZON_H, URGENCY_WEIGHTS
from ..data.instance import Customer, Instance
from .decay import quality_at_constant_temp


def remaining_shelf_life_h(customer: Customer) -> float:
    """Hours of shelf life left at dispatch, at the product's setpoint."""
    p = PRODUCTS[customer.product]
    return max(0.25, p.shelf_life_h - customer.age_at_load_h)


def raw_urgency(customer: Customer, horizon_h: float = URGENCY_HORIZON_H) -> float:
    """Unnormalised urgency for one shipment."""
    p = PRODUCTS[customer.product]
    w_loss, w_life, w_prio = URGENCY_WEIGHTS

    # Component 1: quality lost if this shipment sat in the truck for the horizon.
    # Evaluated slightly above setpoint, since real transit never holds setpoint
    # exactly -- door openings and thermal lag guarantee some excursion.
    projected = quality_at_constant_temp(
        customer.product, p.setpoint + 1.5, horizon_h, customer.age_at_load_h
    )
    loss = 1.0 - projected

    # Component 2: inverse remaining shelf life, scaled by the horizon so the term
    # is 1.0 when the goods expire exactly at the end of the horizon.
    life = min(1.0, horizon_h / remaining_shelf_life_h(customer))

    return w_loss * loss + w_life * life + w_prio * customer.priority


def urgency_scores(instance: Instance, horizon_h: float = URGENCY_HORIZON_H) -> dict[int, float]:
    """Normalised urgency per customer id, in [0, 1].

    Normalisation is min-max across the instance. If every shipment is equally
    urgent the scores collapse to 1.0 for all -- correct behaviour, since no
    prioritisation is possible and the optimizer should fall back to pure cost.
    """
    raw = {c.id: raw_urgency(c, horizon_h) for c in instance.customers}
    if not raw:
        return {}
    lo, hi = min(raw.values()), max(raw.values())
    if hi - lo < 1e-9:
        return {k: 1.0 for k in raw}
    return {k: (v - lo) / (hi - lo) for k, v in raw.items()}


def spoilage_value_at_risk(instance: Instance) -> dict[int, float]:
    """Currency value of each shipment, for pricing spoilage in the cost metric."""
    return {c.id: c.demand * PRODUCTS[c.product].unit_value for c in instance.customers}
