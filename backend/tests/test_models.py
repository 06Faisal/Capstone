import math

import pytest

from app import catalogue, quality
from app.models import CheckItem
from app.replan import duration


def item(name, cat, lo, hi):
    return CheckItem(product=name, category=cat, storage_min_c=lo, storage_max_c=hi)


def test_shelf_life_means_time_to_acceptance_level():
    assert quality.quality_after(1.0, 120, 120) == pytest.approx(0.70)
    assert quality.quality_after(1.0, 120, 0) == 1.0


def test_arrhenius_faster_when_warmer():
    k_cold = quality.rate_per_hour(72, 3, 3)
    k_warm = quality.rate_per_hour(72, 13, 3)
    assert k_cold == pytest.approx(math.log(1 / 0.7) / 72)
    assert k_warm / k_cold == pytest.approx(math.exp(8000 * (1 / 276.15 - 1 / 286.15)))  # about 2.6 times faster at +10 °C


def test_cargo_warms_towards_outside():
    assert quality.cargo_temp_after_failure(3, 30, 0) == 3
    assert quality.cargo_temp_after_failure(3, 30, 6) == pytest.approx(30 - 27 / math.e)


def test_truck_types():
    assert catalogue.truck_type_for(-25, -18) == "frozen"
    assert catalogue.truck_type_for(12, 14) == "cool"
    assert catalogue.truck_type_for(2, 8) == "chilled"


def test_conflicts():
    products = catalogue.default_products()
    fish, curd = item("Rohu fish", "fish and seafood", 0, 2), item("Curd (dahi)", "dairy", 2, 4)
    apple, spinach = item("Shimla apples", "fruit (chill-safe)", 0, 4), item("Spinach (palak)", "vegetables and greens", 0, 4)
    mango = item("Alphonso mango", "fruit (keep cool, not cold)", 12, 14)
    assert "fish smell passes into dairy" in catalogue.conflicts(fish, curd, products)
    assert "gas from ripening fruit spoils leafy produce" in catalogue.conflicts(apple, spinach, products)
    assert any(r.startswith("they need different temperatures") for r in catalogue.conflicts(mango, curd, products))
    assert catalogue.conflicts(curd, item("Toned milk (packet)", "dairy", 2, 4), products) == []


def test_check_for_order_form():
    products = catalogue.default_products()
    result = catalogue.check([item("Covishield (COVID-19 vaccine)", "vaccines and medicines", 2, 8), item("Curd (dahi)", "dairy", 2, 4)], products)
    assert result.lines[0].truck_type == "chilled"
    assert any(k.reason == "medicines travel separately from food" for k in result.lines[0].keep_apart)
    assert len(result.clashes) == 1 and "medicines travel separately" in result.clashes[0]
    assert catalogue.check([item("Odd", "other", 9, 2)], products).lines[0].truck_type is None


def test_duration_text():
    assert duration(0) == "none"
    assert duration(68) == "1 hour 8 minutes"
    assert duration(600) == "about 10 hours"
