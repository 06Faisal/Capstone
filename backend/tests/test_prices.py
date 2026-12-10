"""No prices are built in: ₹ amounts appear only once the office enters its own, and those then steer the planner."""
from tests.test_api import _item, _order
from tests.test_day_logic import _at


def _day(c):
    c.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(c, "First", "Hebbal", [_item(c, "Curd (dahi)", 10)], start="06:00", end="12:00")


def test_without_prices_the_day_shows_km_lateness_and_freshness_but_no_money(empty):
    _day(empty)
    with _at("05:00"):
        plan = empty.get("/plan").json()
        summary = empty.get("/summary").json()
    assert plan["estimatedCost"] is None and plan["totalKm"] > 0 and plan["freshnessLostPct"] >= 0 and plan["lateMinutes"] == 0
    assert summary["cost"] is None and "₹" not in summary["costNote"] and "km" in summary["costNote"]
    assert empty.get("/settings/prices").json() == {"perKm": None, "perLateMinute": None, "perCrate": None}


def test_with_all_three_prices_the_day_is_shown_in_rupees(empty):
    _day(empty)
    with _at("05:00"):
        assert empty.put("/settings/prices", json={"perKm": 30, "perLateMinute": 10}).status_code == 200
        assert empty.get("/plan").json()["estimatedCost"] is None  # one price missing: still no money
        assert empty.put("/settings/prices", json={"perKm": 30, "perLateMinute": 10, "perCrate": 2000}).status_code == 200
        plan = empty.get("/plan").json()
        assert plan["estimatedCost"] and plan["estimatedCost"] >= (plan["totalKm"] - 0.5) * 30  # at least the km, at ₹30
        summary = empty.get("/summary").json()
        assert summary["cost"] is not None and "planned" in summary["costNote"]
        # Clearing them takes the money away again.
        assert empty.put("/settings/prices", json={}).status_code == 200
        assert empty.get("/plan").json()["estimatedCost"] is None


def test_prices_are_checked(empty):
    assert empty.put("/settings/prices", json={"perKm": -5}).status_code == 422
    assert empty.put("/settings/prices", json={"perKm": "lots"}).status_code == 422
