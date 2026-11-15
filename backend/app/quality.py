"""Freshness model from the paper (Section III-A): first-order decay with Arrhenius temperature dependence.

Q(t) = Q0 · exp(−∫ k(T) dt),   k(T) = k_ref · exp[(Ea/R)(1/T_set − 1/T)]

k_ref is calibrated from the product's shelf life: the time, at its storage temperature, until quality
falls to the acceptance level (ACCEPT_QUALITY). So a product "fresh for 5 days" reaches 70% after 5 days.
"""
import math

from . import config


def k_ref_per_hour(shelf_life_hours: float) -> float:
    return math.log(1.0 / config.ACCEPT_QUALITY) / shelf_life_hours


def rate_per_hour(shelf_life_hours: float, temp_c: float, set_c: float) -> float:
    """Decay rate at temp_c for a product whose shelf life is stated at set_c."""
    t, ts = temp_c + 273.15, set_c + 273.15
    return k_ref_per_hour(shelf_life_hours) * math.exp(config.EA_OVER_R * (1.0 / ts - 1.0 / t))


def storage_temp(storage_min_c: float, storage_max_c: float) -> float:
    return (storage_min_c + storage_max_c) / 2.0


def quality_after(q0: float, shelf_life_hours: float, hours: float) -> float:
    """Quality after `hours` kept at its storage temperature."""
    return q0 * math.exp(-k_ref_per_hour(shelf_life_hours) * max(0.0, hours))


def label(q: float) -> str:
    if q >= config.GOOD_QUALITY:
        return "Good"
    if q >= config.OK_QUALITY:
        return "OK"
    return "Watch"


def cargo_temp_after_failure(set_c: float, ambient_c: float, hours_since: float) -> float:
    """Cargo warms towards the outside temperature after the cooling stops (time constant WARMING_TAU_HOURS)."""
    return ambient_c + (set_c - ambient_c) * math.exp(-max(0.0, hours_since) / config.WARMING_TAU_HOURS)
