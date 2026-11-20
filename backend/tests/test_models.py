import math

import pytest

from app import catalogue, quality
from app.models import CheckItem
from app.replan import duration


def item(name, cat, lo, hi):
    return CheckItem(product=name, category=cat, storage_min_c=lo, storage_max_c=hi)


def test_freshness_halves_after_half_life():
    assert quality.quality_after(1.0, 120, 120) == pytest.approx(0.50)
    assert quality.quality_after(1.0, 120, 0) == 1.0


def test_arrhenius_faster_when_warmer():
    k_cold = quality.rate_per_hour(72, 3, 3)
    k_warm = quality.rate_per_hour(72, 13, 3)
    assert k_cold == pytest.approx(math.log(2) / 72)
    assert k_warm / k_cold == pytest.approx(math.exp(8000 * (1 / 276.15 - 1 / 286.15)))  # about 2.6 times faster at +10 °C


def test_cargo_warms_towards_outside():
    assert quality.cargo_temp_after_failure(3, 30, 0) == 3
    assert quality.cargo_temp_after_failure(3, 30, 6) == pytest.approx(30 - 27 / math.e)


def test_truck_types():
    assert catalogue.truck_type_for(-25, -18) == "frozen"
    assert catalogue.truck_type_for(12, 14) == "cool"
    assert catalogue.truck_type_for(2, 8) == "chilled"
    assert catalogue.truck_type_for(7, 10) == "chilled"  # shares more with the chilled range than the cool one
    assert catalogue.truck_type_for(8.5, 9.5) is None and catalogue.truck_type_for(16, 20) is None


def test_conflicts():
    products = catalogue.default_products()
    fish, curd = item("Rohu fish", "fish and seafood", 0, 2), item("Curd (dahi)", "dairy", 2, 4)
    apple, spinach = item("Shimla apples", "fruit (chill-safe)", 0, 4), item("Spinach (palak)", "vegetables and greens", 0, 4)
    mango = item("Alphonso mango", "fruit (keep cool, not cold)", 12, 14)
    assert catalogue.SMELL in catalogue.conflicts(fish, curd, products)
    assert catalogue.GAS in catalogue.conflicts(apple, spinach, products)
    assert catalogue.RAW in catalogue.conflicts(fish, apple, products)
    frozen_chicken, ice_cream = item("Frozen chicken", "frozen food", -25, -18), item("Ice cream", "frozen food", -25, -18)
    assert catalogue.conflicts(frozen_chicken, ice_cream, products) == []  # both frozen solid and sealed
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


def test_warm_reading_speeds_up_spoilage():
    from app.models import OrderItem
    from app.planner import _item_quality
    milk = OrderItem(product="Milk", category="dairy", quantity=1, unit="litres", half_life_hours=240, storage_min_c=2, storage_max_c=4)
    normal = _item_quality(milk, 1.0, 360, 600, None, 3.0)
    warm = _item_quality(milk, 1.0, 360, 600, None, 3.0, readings=[(400, 12.0)])
    assert normal == pytest.approx(0.5 ** (4 / 240))
    assert warm < normal


def test_records_saved_with_shelf_life_still_load():
    from app.models import Product
    p = Product.model_validate_json('{"name": "Milk", "category": "dairy", "storageMinC": 2, "storageMaxC": 4, "shelfLifeHours": 72, "defaultUnit": "litres"}')
    assert p.half_life_hours == 140  # 72 h to 70% freshness = 140 h to 50%


def test_new_products_get_suggested_traits(tmp_path, monkeypatch):
    from app import ai, config
    from app.store import Store
    store = Store(str(tmp_path / "t.db"), url="")
    assert ai.suggest("Durian", "fruit (chill-safe)", store).source == "default"  # no key: the usual traits of its kind
    calls = []

    class Answer:
        status_code = 200
        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '{"strong_odour": true, "absorbs_odour": false, "ethylene_producer": true, '
                                                                     '"ethylene_sensitive": false, "raw_meat_or_fish": false, "ready_to_eat": true, "medicine": false}'}]}}]}
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "USE_ONLINE_SERVICES", True)
    monkeypatch.setattr(ai.httpx, "post", lambda *a, **k: calls.append(k) or Answer())
    first = ai.suggest("Durian", "fruit (chill-safe)", store)
    assert first.source == "ai" and first.strong_odour and first.ethylene_producer
    assert ai.suggest("durian ", "fruit (chill-safe)", store).strong_odour and len(calls) == 1  # remembered, asked once
    assert calls[0]["headers"]["x-goog-api-key"] == "test-key"
