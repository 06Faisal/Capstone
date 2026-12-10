"""Open doors warm the goods still on board: the freshness forecast, the driver's timer and the day report count it."""
import math

from app import config, quality
from tests.test_api import _item, _order
from tests.test_day_logic import _at, _record


def test_the_longer_the_doors_are_open_the_more_freshness_is_lost():
    lost = [1 - math.exp(-quality.door_exposure(48, 3, 4, 32, m)) for m in (0, 5, 15, 60)]
    assert lost[0] == 0 and lost == sorted(lost) and lost[3] > 10 * lost[1]
    # Nothing warms on a day colder than the truck, and goods cool back after the doors close.
    assert quality.door_exposure(48, 3, 4, 2, 30) == 0
    assert quality.door_rise(4, 32, 10, 10) > quality.door_rise(4, 32, 10, 40) > 0


def _day(c):
    c.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(c, "First", "Hebbal", [_item(c, "Strawberries", 10)], start="06:00", end="12:00")
    _order(c, "Second", "Yelahanka", [_item(c, "Spinach (palak)", 10)], start="06:00", end="12:00")
    with _at("06:00"):
        assert c.post("/driver/C-01/loading", json={"doorSeconds": 600, "stopsLoaded": 2}).status_code == 204
        return c.get("/driver/C-01/route").json()



def test_the_drivers_timer_knows_what_open_doors_cost_the_other_goods(empty):
    route = _day(empty)
    effect = route["doorEffect"]
    assert [e["minutes"] for e in effect] == [5, 10, 15, 20, 30, 45, 60]
    assert all(a["lostPct"] <= b["lostPct"] for a, b in zip(effect, effect[1:])) and effect[-1]["lostPct"] > 0
    # Only the goods for later stops count: the next stop's goods are being unloaded.
    assert route["stops"][1]["shop"] in effect[-1]["product"]


def test_doors_open_far_too_long_are_reported_with_their_cost(empty):
    route = _day(empty)
    first = route["stops"][0]
    with _at("07:00"):
        assert empty.post("/driver/C-01/deliveries", json={**_record(first, "C-01"), "doorSeconds": 50 * 60}).status_code == 204
        events = empty.get("/summary").json()["events"]
    note = next(e for e in events if e["title"].startswith("Doors open 50 min"))
    assert "lost up to" in note["detail"] and route["stops"][1]["shop"] in note["detail"]


def test_a_usual_opening_is_not_reported(empty):
    route = _day(empty)
    first = route["stops"][0]
    with _at("07:00"):
        assert empty.post("/driver/C-01/deliveries", json={**_record(first, "C-01"), "doorSeconds": 4 * 60}).status_code == 204
        assert not any(e["title"].startswith("Doors open") for e in empty.get("/summary").json()["events"])


def test_real_door_times_change_the_forecast_for_the_next_stops(empty):
    from app import planner
    from app.planner import Progress
    _day(empty)
    svc = empty.app.state.service
    plan = svc.stored_plan()
    r = plan.routes[0]
    first = r.stops[0]
    hot = [35.0] * 24
    quick = planner.schedule(r, svc.store, hot, progress=Progress(loaded_at=360, delivered={first.key: 420}, door_minutes={first.key: 2}))
    slow = planner.schedule(r, svc.store, hot, progress=Progress(loaded_at=360, delivered={first.key: 420}, door_minutes={first.key: 60}))
    assert slow.qualities[1][0] < quick.qualities[1][0]
    assert slow.qualities[0] == quick.qualities[0]  # the first stop's own goods left the truck: its opening does not count for them
    assert config.DOOR_MINUTES > 0

