"""Freshness model from the paper (Section III-A): first-order decay with Arrhenius temperature dependence.

Q(t) = Q0 · exp(−∫ k(T) dt),   k(T) = k_ref · exp[(Ea/R)(1/T_set − 1/T)]

k_ref = ln 2 / half-life, where the half-life is the time, at the product's storage temperature, for its freshness
to halve. A delivery below the acceptance level (ACCEPT_QUALITY, 70%) is rejected.
"""
import math

from . import config


def k_ref_per_hour(half_life_hours: float) -> float:
    return math.log(2.0) / half_life_hours


def rate_per_hour(half_life_hours: float, temp_c: float, set_c: float) -> float:
    """Decay rate at temp_c for a product whose half-life is stated at set_c."""
    t, ts = temp_c + 273.15, set_c + 273.15
    return k_ref_per_hour(half_life_hours) * math.exp(config.EA_OVER_R * (1.0 / ts - 1.0 / t))


def exposure(half_life_hours: float, hours: float) -> float:
    """Risk score: planned hours on the road × spoilage rate (about the share of freshness lost on the way)."""
    return k_ref_per_hour(half_life_hours) * max(0.0, hours)


def storage_temp(storage_min_c: float, storage_max_c: float) -> float:
    return (storage_min_c + storage_max_c) / 2.0


def quality_after(q0: float, half_life_hours: float, hours: float) -> float:
    """Quality after `hours` kept at its storage temperature."""
    return q0 * math.exp(-k_ref_per_hour(half_life_hours) * max(0.0, hours))


def label(q: float) -> str:
    if q >= config.GOOD_QUALITY:
        return "Good"
    if q >= config.OK_QUALITY:
        return "OK"
    return "Watch"


def cargo_temp_after_failure(set_c: float, ambient_c: float, hours_since: float) -> float:
    """Cargo warms towards the outside temperature after the cooling stops (time constant WARMING_TAU_HOURS)."""
    return ambient_c + (set_c - ambient_c) * math.exp(-max(0.0, hours_since) / config.WARMING_TAU_HOURS)


def door_rise(set_c: float, ambient_c: float, open_minutes: float, since_open: float) -> float:
    """How much warmer than usual the goods on board are `since_open` minutes after the doors opened, for an opening of
    `open_minutes`: they warm towards the outside temperature while the doors are open, and cool back after they close."""
    gap = max(0.0, ambient_c - set_c)
    if since_open <= 0 or gap == 0:
        return 0.0
    if since_open <= open_minutes:
        return gap * (1.0 - math.exp(-since_open / config.DOOR_WARM_TAU_MINUTES))
    peak = gap * (1.0 - math.exp(-open_minutes / config.DOOR_WARM_TAU_MINUTES))
    return peak * math.exp(-(since_open - open_minutes) / config.DOOR_COOL_TAU_MINUTES)


def door_exposure(half_life_hours: float, store_c: float, set_c: float, ambient_c: float, open_minutes: float, until: float = math.inf) -> float:
    """The extra decay (the exponent in Q = Q0·e^−x) one door opening adds to a product on board, counted up to `until`
    minutes after the doors opened (by default: until the goods are cold again)."""
    end = min(until, open_minutes + 5 * config.DOOR_COOL_TAU_MINUTES)
    x, t, step = 0.0, 0.0, 1.0
    base = rate_per_hour(half_life_hours, store_c, store_c)
    while t < end:
        dt_min = min(step, end - t)
        rise = door_rise(set_c, ambient_c, open_minutes, t + dt_min / 2)
        x += (rate_per_hour(half_life_hours, store_c + rise, store_c) - base) * dt_min / 60.0
        t += dt_min
    return x
