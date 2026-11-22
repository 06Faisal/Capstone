"""Orders for a later day: they wait, are left out of today's plan, can be planned in draft ahead of time, and are
planned on their own day. An order whose day passed without it being delivered is carried over to today."""
import datetime as dt

from app import config, live
from app.models import Order

MILK = {"product": "Toned milk (packet)", "category": "dairy", "quantity": 40, "unit": "litres", "halfLifeHours": 96, "storageMinC": 2, "storageMaxC": 6}
TODAY = live.today()
TOMORROW = TODAY + dt.timedelta(days=1)


def _order(shop: str, day=None, drop="Jayanagar", item=MILK) -> dict:
    body = {"shop": shop, "pickup": "Peenya depot", "drop": drop, "items": [item], "deliverFrom": "08:00", "deliverUntil": "13:00", "packedOn": TODAY.isoformat()}
    return body | ({"deliverOn": day.isoformat()} if day else {})


def _setup(empty):
    assert empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 300, "driver": "Ravi"}).status_code == 201


def _shops(plan: dict) -> set[str]:
    return {s["shop"] for r in plan["routes"] for s in r["stops"]}


def test_an_order_without_a_day_is_for_today(empty):
    _setup(empty)
    order = empty.post("/orders", json=_order("Today Shop")).json()
    assert order["deliverOn"] == TODAY.isoformat()
    assert _shops(empty.get("/plan").json()) == {"Today Shop"}


def test_orders_for_a_later_day_wait_for_it(empty):
    _setup(empty)
    empty.post("/orders", json=_order("Today Shop"))
    later = empty.post("/orders", json=_order("Tomorrow Shop", TOMORROW, drop="Hebbal"))
    assert later.status_code == 201, later.text
    assert _shops(empty.get("/plan").json()) == {"Today Shop"}  # not in today's plan
    listed = {o["shop"]: o for o in empty.get("/orders").json()}
    assert listed["Today Shop"]["due"] and not listed["Tomorrow Shop"]["due"]
    assert [o["shop"] for o in empty.get("/orders").json()] == ["Today Shop", "Tomorrow Shop"]  # today's first


def test_adding_an_order_for_a_later_day_does_not_disturb_today(empty):
    _setup(empty)
    empty.post("/orders", json=_order("Today Shop"))
    empty.get("/plan")
    empty.post("/driver/C-01/loading", json={"doorSeconds": 60, "stopsLoaded": 1})  # the day has started
    empty.post("/orders", json=_order("Tomorrow Shop", TOMORROW))
    assert empty.get("/plan").json()["outdated"] is False  # nothing to re-plan today


def test_a_draft_plan_for_a_later_day(empty):
    _setup(empty)
    empty.post("/orders", json=_order("Today Shop"))
    empty.post("/orders", json=_order("Tomorrow Shop", TOMORROW, drop="Hebbal"))
    empty.post("/trucks/C-01/available", json={"available": False})  # off today, but tomorrow is another day
    draft = empty.get(f"/plan/preview?day={TOMORROW.isoformat()}")
    assert draft.status_code == 200, draft.text
    assert _shops(draft.json()) == {"Tomorrow Shop"} and draft.json()["conditions"]["traffic"] == "typical"
    assert empty.get(f"/plan/preview?day={TODAY.isoformat()}").status_code == 409
    assert empty.get("/plan/preview?day=not-a-date").status_code == 422
    assert _svc_orders(empty) == 2  # nothing was saved or changed by the draft


def _svc_orders(client) -> int:
    return len(client.get("/orders").json())


def test_dates_are_checked(empty):
    yesterday = TODAY - dt.timedelta(days=1)
    r = empty.post("/orders", json=_order("Late", yesterday) | {"packedOn": yesterday.isoformat()})
    assert r.status_code == 409 and "has passed" in r.json()["detail"]
    far = TODAY + dt.timedelta(days=config.MAX_DAYS_AHEAD + 1)
    assert empty.post("/orders", json=_order("Far", far)).status_code == 409
    early_packing = _order("Odd", TOMORROW) | {"packedOn": (TOMORROW + dt.timedelta(days=1)).isoformat()}
    assert empty.post("/orders", json=early_packing).status_code == 422


def test_the_daily_limit_counts_each_day_on_its_own(empty, monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDERS", 1)
    _setup(empty)
    assert empty.post("/orders", json=_order("A")).status_code == 201
    assert empty.post("/orders", json=_order("B")).status_code == 409  # today is full
    assert empty.post("/orders", json=_order("C", TOMORROW)).status_code == 201  # tomorrow is not


def test_an_order_whose_day_passed_is_carried_over_to_today(empty):
    _setup(empty)
    svc = empty.app.state.service
    cheese = MILK | {"product": "Cheddar", "halfLifeHours": 2000}  # still fresh after two days
    order = empty.post("/orders", json=_order("Missed Shop", item=cheese)).json()
    stored = svc.store.get("orders", order["id"], Order)
    two_days_ago = TODAY - dt.timedelta(days=2)
    svc.store.put("orders", order["id"], stored.model_copy(update={"deliver_on": two_days_ago, "packed_on": two_days_ago}))  # as if entered for two days ago
    listed = empty.get("/orders").json()[0]
    assert listed["due"] and listed["carriedOver"]
    assert _shops(empty.get("/plan").json()) == {"Missed Shop"}
    # Changing it keeps its first day; it cannot be moved to another past day.
    three_days_ago = TODAY - dt.timedelta(days=3)
    keep = empty.put(f"/orders/{order['id']}", json=_order("Missed Shop", two_days_ago, item=cheese) | {"packedOn": three_days_ago.isoformat()})
    assert keep.status_code == 200, keep.text
    assert empty.put(f"/orders/{order['id']}", json=_order("Missed Shop", three_days_ago, item=cheese) | {"packedOn": three_days_ago.isoformat()}).status_code == 409


def test_orders_saved_before_dates_existed_are_for_today(empty):
    _setup(empty)
    svc = empty.app.state.service
    order = empty.post("/orders", json=_order("Old Shop")).json()
    stored = svc.store.get("orders", order["id"], Order)
    svc.store.put("orders", order["id"], stored.model_copy(update={"deliver_on": None}))
    assert empty.get("/orders").json()[0]["due"]
    assert _shops(empty.get("/plan").json()) == {"Old Shop"}


def test_a_later_day_becomes_today(empty, monkeypatch):
    _setup(empty)
    empty.post("/orders", json=_order("Tomorrow Shop", TOMORROW))
    assert _shops(empty.get("/plan").json()) == set()
    monkeypatch.setattr(live, "today", lambda: TOMORROW)
    assert _shops(empty.get("/plan").json()) == {"Tomorrow Shop"}
