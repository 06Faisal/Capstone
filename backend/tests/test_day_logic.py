"""What must stay true once real trucks are out: re-planning, deliveries, problems and saving from several servers at once."""
import os
import time

import pytest

from fastapi.testclient import TestClient

from app import config, geo, live, planner, replan
from app.main import create_app
from app.models import StopMove
from app.service import Conflict, Service
from app.store import Store
from tests.sample_day import SIGNATURE
from tests.test_api import _item, _order


def _svc(client) -> Service:
    return client.app.state.service


def _record(stop: dict, truck: str, take=None) -> dict:
    return {"truckId": truck, "stopId": stop["stopId"], "doorSeconds": 120, "receivedBy": "R", "signature": SIGNATURE,
            "delivered": [{"name": i["name"], "delivered": i["quantity"] if take is None else take, "expected": i["quantity"], "unit": i["unit"]} for i in stop["items"]]}


def _at(clock: str):
    """Runs the next lines as if it were `clock` (HH:MM)."""
    class At:
        def __enter__(self):
            self.before, config.FIXED_CLOCK = config.FIXED_CLOCK, clock

        def __exit__(self, *exc):
            config.FIXED_CLOCK = self.before
    return At()


# ---------------- Planning again during the day
def _choose_open_problems(client):
    for p in client.get("/problems").json():
        if p["options"] and not p["chosenOptionId"]:
            client.post(f"/problems/{p['id']}/choose", json={"optionId": p["options"][0]["id"]})


def test_planning_again_never_delivers_a_part_twice(client):
    """Sai Stores' apples and fish travel on two trucks; one part was delivered. Planning again keeps only the other part."""
    plan = client.get("/plan").json()
    parts = [(r["truckId"], s) for r in plan["routes"] for s in r["stops"] if s["shop"] == "Sai Stores"]
    assert len(parts) == 2
    if not any(s["status"] == "done" for _, s in parts):  # deliver one part (the trucks are loaded in the sample morning)
        truck, stop = parts[0]
        assert client.post(f"/driver/{truck}/deliveries", json=_record(stop, truck)).status_code == 204
        parts = [(r["truckId"], s) for r in client.get("/plan").json()["routes"] for s in r["stops"] if s["shop"] == "Sai Stores"]
    delivered = [it["name"] for _, s in parts if s["status"] == "done" for it in s["items"]]
    open_part = [it["name"] for _, s in parts if s["status"] != "done" for it in s["items"]]
    assert delivered and open_part
    _choose_open_problems(client)
    after = client.post("/plan/rebuild").json()
    planned = [it["name"] for r in after["routes"] for s in r["stops"] if s["shop"] == "Sai Stores" for it in s["items"]]
    assert planned == open_part
    order = next(o for o in client.get("/orders").json() if o["shop"] == "Sai Stores")
    assert [it["product"] for it in order["items"]] == open_part  # the delivered part left the order


def test_planning_again_starts_now_and_trucks_on_the_road_keep_their_goods(client):
    before = {r["truckId"]: {s["orderId"] for s in r["stops"] if s["status"] != "done"} for r in client.get("/plan").json()["routes"]}
    _choose_open_problems(client)
    after = client.post("/plan/rebuild").json()
    now = planner.minute_of("08:42")
    for r in after["routes"]:
        assert all(planner.minute_of(s["eta"]) >= now for s in r["stops"] if s["eta"] != "Waiting"), r["truckId"]
        if r["truckId"] in before and before[r["truckId"]]:  # loaded this morning and still out: same goods, no new loading
            assert {s["orderId"] for s in r["stops"]} == before[r["truckId"]]
            assert r["loadedAt"] or not r["needsLoading"]


def test_a_new_plan_waits_for_open_decisions(client):
    r = client.post("/plan/rebuild")
    assert r.status_code == 409 and "Problems screen" in r.json()["detail"]


# ---------------- Deliveries
def test_a_delivery_is_recorded_for_the_order_even_if_the_stops_were_reordered(client):
    route = client.get("/driver/C-04/route").json()
    nxt = next(s for s in route["stops"] if s["status"] == "next")
    later = [s for s in route["stops"] if s["status"] == "later"]
    assert later
    # The office moves the last stop in front while the driver is unloading at `nxt`.
    _svc(client).move_stop(StopMove(from_truck="C-04", stop_id=later[-1]["stopId"], to_truck="C-04", to_position=nxt["number"]))
    assert client.post("/driver/C-04/deliveries", json=_record(nxt, "C-04")).status_code == 204
    after = {s["orderId"]: s for s in client.get("/driver/C-04/route").json()["stops"]}
    assert after[nxt["orderId"]]["status"] == "done" and after[later[-1]["orderId"]]["status"] != "done"


def test_a_delivery_is_checked_against_what_the_truck_carries(client):
    route = client.get("/driver/C-04/route").json()
    nxt = next(s for s in route["stops"] if s["status"] == "next")
    too_much = _record(nxt, "C-04", take=10**4)
    assert client.post("/driver/C-04/deliveries", json=too_much).status_code == 409
    wrong = {**_record(nxt, "C-04"), "delivered": [{"name": "Gold bars", "delivered": 1, "expected": 1, "unit": "boxes"}]}
    assert client.post("/driver/C-04/deliveries", json=wrong).status_code == 409
    gone = {**_record(nxt, "C-04"), "stopId": "nope"}
    assert client.post("/driver/C-04/deliveries", json=gone).status_code == 404


def test_goods_a_shop_did_not_take_stay_on_board(client):
    route = client.get("/driver/C-04/route").json()
    nxt = next(s for s in route["stops"] if s["status"] == "next")
    before = route["loadedCrates"]
    assert client.post("/driver/C-04/deliveries", json=_record(nxt, "C-04", take=0)).status_code == 204
    assert client.get("/driver/C-04/route").json()["loadedCrates"] == before


# ---------------- The live view follows what really happened
def _one_truck_day(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "First", "Hebbal", [_item(empty, "Curd (dahi)", 10)], start="06:00", end="12:00")
    _order(empty, "Second", "Yelahanka", [_item(empty, "Toned milk (packet)", 10)], start="06:00", end="12:00")


def test_arrival_times_follow_the_real_loading_and_deliveries(empty):
    _one_truck_day(empty)
    with _at("05:00"):
        planned = empty.get("/driver/C-01/route").json()
    first = planned["stops"][0]
    with _at("09:00"):  # not loaded yet at 09:00: it cannot arrive before it leaves
        waiting = empty.get("/driver/C-01/route").json()
        assert planner.minute_of(waiting["stops"][0]["eta"]) > planner.minute_of("09:00")
        assert empty.post("/driver/C-01/loading", json={"doorSeconds": 600, "stopsLoaded": 2}).status_code == 204
    with _at("10:30"):
        assert empty.post("/driver/C-01/deliveries", json=_record(first, "C-01")).status_code == 204
        after = empty.get("/driver/C-01/route").json()
    assert after["stops"][0]["deliveredAt"] == "10:30"
    assert planner.minute_of(after["stops"][1]["eta"]) > planner.minute_of("10:30")
    assert planner.minute_of(after["stops"][1]["eta"]) > planner.minute_of(planned["stops"][1]["eta"])


# ---------------- Problems
def test_a_shop_that_cannot_take_its_goods_does_not_block_the_driver(client):
    route = client.get("/driver/C-04/route").json()
    stuck = next(s for s in route["stops"] if s["status"] == "next")
    p = client.post("/driver/C-04/problems", json={"kind": "cannot-deliver", "note": "Shutter down"}).json()
    assert {o["id"] for o in p["options"]} == {"later", "return"} and stuck["shop"] in p["summary"]
    after = client.get("/driver/C-04/route").json()
    assert after["stops"][-1]["orderId"] == stuck["orderId"]  # moved to the end until the office decides
    if len([s for s in after["stops"] if s["status"] != "done"]) > 1:
        assert next(s for s in after["stops"] if s["status"] == "next")["orderId"] != stuck["orderId"]
    back = next(o for o in p["options"] if o["id"] == "return")
    assert any(e["eta"] == "Not today" for e in back["effects"])
    assert client.post(f"/problems/{p['id']}/choose", json={"optionId": "return"}).status_code == 200
    assert stuck["orderId"] not in {s["orderId"] for s in client.get("/driver/C-04/route").json()["stops"]}
    assert any(o["id"] == stuck["orderId"] for o in client.get("/orders").json())  # still on the order list, to plan again


def test_a_mistyped_temperature_is_put_right_by_the_next_reading(client):
    warm = client.post("/driver/C-04/temperature", json={"tempC": 30}).json()  # meant 3.0
    assert warm["tooWarm"] and warm["problem"]
    assert client.get("/driver/C-04/route").json()["status"] == "Cooling failed"
    assert not client.post("/driver/C-04/temperature", json={"tempC": 3}).json()["tooWarm"]
    assert client.get("/driver/C-04/route").json()["status"] != "Cooling failed"
    assert any("works again" in e["title"] for e in client.get("/summary").json()["events"])
    # A later real failure is reported again.
    again = client.post("/driver/C-04/temperature", json={"tempC": 12}).json()
    assert again["problem"] and client.get("/driver/C-04/route").json()["status"] == "Cooling failed"


def test_options_worked_out_for_an_older_situation_are_not_applied(client):
    traffic = client.post("/driver/C-04/problems", json={"kind": "traffic"}).json()
    client.post("/driver/C-04/problems", json={"kind": "cooling"})  # the truck's situation changes before anyone chose
    r = client.post(f"/problems/{traffic['id']}/choose", json={"optionId": "keep"})
    assert r.status_code == 409 and "no longer apply" in r.json()["detail"]
    kept = next(p for p in client.get("/problems").json() if p["id"] == traffic["id"])
    assert kept["options"] == [] and "no longer apply" in kept["summary"]


def test_one_spare_truck_is_never_sent_twice(client):
    first = next(p for p in client.get("/problems").json() if p["truckId"] == "C-03")
    second = client.post("/driver/C-04/problems", json={"kind": "breakdown"}).json()
    assert any(o["id"] == "spare" for o in second["options"])
    assert client.post(f"/problems/{first['id']}/choose", json={"optionId": "spare"}).status_code == 200
    r = client.post(f"/problems/{second['id']}/choose", json={"optionId": "spare"})
    assert r.status_code == 409 and "already out" in r.json()["detail"]
    assert [r["truckId"] for r in client.get("/plan").json()["routes"]].count("C-05") == 1


# ---------------- Trucks
def test_a_truck_with_goods_on_board_cannot_be_removed_or_switched_off(client):
    assert client.delete("/trucks/C-04").status_code == 409
    assert client.post("/trucks/C-04/available", json={"available": False}).status_code == 409
    assert client.post("/trucks/C-05/available", json={"available": False}).status_code == 204  # the spare is at the depot


# ---------------- Saving
def test_two_changes_at_the_same_moment_never_overwrite_each_other(client):
    svc = _svc(client)
    mine = svc.stored_plan()
    svc.record_temperature("C-04", 3.5)  # someone else saves first
    live.find_route(mine, "C-04").readings.append((600.0, 4.0))
    try:
        svc._save_plan(mine)
        raise AssertionError("an outdated plan was saved")
    except Conflict:
        pass
    assert [c for _, c in live.find_route(svc.stored_plan(), "C-04").readings][-1] == 3.5


def test_unreadable_records_are_kept(tmp_path):
    store = Store(str(tmp_path / "s.db"), url="")
    store._run("INSERT INTO records (collection, id, body, seq) VALUES ('orders', 'bad', '{\"shop\": 1}', 1)")
    svc = Service(store)
    assert svc.orders() == [] and store.get_raw("orders", "bad") is not None


def test_monthly_allowances_survive_quiet_days(tmp_path):
    store = Store(str(tmp_path / "s.db"), url="")
    assert store.spend("google-elements:2026-11", 4000, 4500)
    store._run("DELETE FROM rate_limits WHERE window_start < ?", (int(time.time()) + 10,))  # what the clean-up of old request counts does
    assert store.spent("google-elements:2026-11") == 4000 and not store.spend("google-elements:2026-11", 600, 4500)


@pytest.mark.skipif(bool(os.getenv("TEST_DATABASE_URL")), reason="checks the SQLite case")
def test_production_needs_a_real_database(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setattr(config, "APP_PASSWORD", "x")
    with TestClient(create_app(Store(str(tmp_path / "p.db"), url=""))) as c:
        r = c.get("/trucks")
        assert r.status_code == 503 and "DATABASE_URL" in r.json()["detail"]


# ---------------- Places and products
def test_known_areas_match_whole_words_only():
    assert geo._known_area("5, bellary road, hebbal") is not None
    assert geo._known_area("hebbalu cross, mysuru") is None


def test_a_new_product_counts_as_a_change_to_the_plan(empty):
    _one_truck_day(empty)
    key = _svc(empty).stored_plan().key
    product = {"name": "Kefir", "category": "dairy", "storageMinC": 2, "storageMaxC": 6, "halfLifeHours": 300, "defaultUnit": "litres"}
    assert empty.post("/products", json=product).status_code == 201
    assert _svc(empty).stored_plan().key != key


def test_route_shape_ignores_what_only_adds_up_during_the_day(client):
    r = live.find_route(_svc(client).stored_plan(), "C-04")
    before = replan.shape(r)
    r.readings.append((600.0, 3.0))
    assert replan.shape(r) == before
    r.stops.reverse()
    assert replan.shape(r) != before


# ---------------- Truck temperatures
def test_each_truck_is_set_for_the_goods_it_carries(client):
    for r in client.get("/plan").json()["routes"]:
        items = [it for s in r["stops"] for it in s["items"]]
        products = {p["name"]: p for p in client.get("/products").json()}
        lo = max(products[it["name"]]["storageMinC"] for it in items)
        hi = min(products[it["name"]]["storageMaxC"] for it in items)
        assert lo <= r["setTemp"] <= hi, (r["truckId"], r["setTemp"], lo, hi)  # never outside what any product on board accepts


def test_goods_no_truck_can_keep_are_left_out_with_the_reason(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    empty.post("/trucks", json={"id": "K-01", "type": "cool", "capacity": 100, "driver": "D"})
    odd = {"product": "Seed potatoes", "category": "vegetables and greens", "quantity": 5, "unit": "crates", "halfLifeHours": 2000, "storageMinC": 8.5, "storageMaxC": 9.5}
    _order(empty, "Farm", "Hebbal", [odd])
    plan = empty.get("/plan").json()
    assert plan["routes"] == [] and any("no truck can keep Seed potatoes" in u for u in plan["unplanned"])
    line = empty.post("/check", json=[{k: odd[k] for k in ("product", "category", "storageMinC", "storageMaxC")}]).json()["lines"][0]
    assert line["truckType"] is None and "No truck can keep" in line["problem"]


def test_too_warm_depends_on_the_goods_on_board(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "Fish shop", "Hebbal", [_item(empty, "Rohu fish", 50)])  # kept at 0 to 2 °C
    route = empty.get("/driver/C-01/route").json()
    assert route["setTemp"] == 1 and route["maxTemp"] == 3
    assert empty.post("/driver/C-01/temperature", json={"tempC": 4}).json()["tooWarm"]  # fine for milk, too warm for fish


def test_medicines_get_no_margin(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "Clinic", "Hebbal", [_item(empty, "Insulin", 50)])  # 2 to 8 °C
    assert empty.get("/driver/C-01/route").json()["maxTemp"] == 8
    assert empty.post("/driver/C-01/temperature", json={"tempC": 8.4}).json()["tooWarm"]


def test_big_days_ask_the_route_service_in_blocks(tmp_path, monkeypatch):
    """250 places are asked for in blocks of at most 100, and the answers fill one full table."""
    asked = []

    def fake(url, params=None, timeout=8.0):
        coords = url.rsplit("/", 1)[1].split(";")
        assert len(coords) <= 100
        src = [int(x) for x in params["sources"].split(";")] if "sources" in params else list(range(len(coords)))
        dst = [int(x) for x in params["destinations"].split(";")] if "destinations" in params else list(range(len(coords)))
        asked.append(len(coords))
        lat = lambda k: float(coords[k].split(",")[1])  # noqa: E731
        return {"code": "Ok", "durations": [[abs(lat(a) - lat(b)) * 6000 for b in dst] for a in src],
                "distances": [[abs(lat(a) - lat(b)) * 100000 for b in dst] for a in src]}
    monkeypatch.setattr(geo, "_get", fake)
    points = [(12.0 + i / 1000, 77.5) for i in range(250)]
    minutes, km = geo._road_table(points, Store(str(tmp_path / "g.db"), url=""))
    assert len(asked) == 25 and max(asked) <= 100
    assert abs(km[3][240] - 23.7) < 1e-6 and abs(minutes[240][3] - 23.7) < 1e-6 and km[7][7] == 0


def test_no_driver_works_longer_than_the_law_allows(client):
    store = _svc(client).store
    ambient = _svc(client).ambient(_svc(client).stored_plan())
    for r in _svc(client).stored_plan().routes:
        if r.via is None and r.hold_position is None:
            sched = planner.schedule(r, store, ambient)
            work = sum(1 for _ in r.stops) * config.SERVICE_MINUTES
            assert sched.waypoints[-1].arrive - r.start_minute <= config.MAX_SPREAD_HOURS * 60 + 60  # morning plan, before any problem
            assert work <= config.MAX_WORK_HOURS * 60


def test_stops_beyond_a_working_day_are_left_out_with_the_reason(empty, monkeypatch):
    monkeypatch.setattr(config, "MAX_WORK_HOURS", 0.5)
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 300, "driver": "D"})
    for shop, place in (("A", "Hebbal"), ("B", "Whitefield"), ("C", "Kengeri"), ("D", "Electronic City")):
        _order(empty, shop, place, [_item(empty, "Curd (dahi)", 5)], start="06:00", end="20:00")
    plan = empty.get("/plan").json()
    assert any("working day" in u for u in plan["unplanned"])
    assert any("works more than 0.5 hours" in c for c in plan["checks"])


# ---------------- Driver app without signal
def test_a_change_sent_twice_is_made_once(client):
    route = client.get("/driver/C-04/route").json()
    nxt = next(s for s in route["stops"] if s["status"] == "next")
    headers = {"Idempotency-Key": "a1b2c3d4-0000-4000-8000-000000000001"}
    first = client.post("/driver/C-04/problems", json={"kind": "other", "note": "Mirror"}, headers=headers)
    again = client.post("/driver/C-04/problems", json={"kind": "other", "note": "Mirror"}, headers=headers)
    assert first.status_code == again.status_code == 201 and first.json()["id"] == again.json()["id"]
    assert sum(p["summary"].endswith("Mirror") for p in client.get("/problems").json()) == 1
    d = {"Idempotency-Key": "a1b2c3d4-0000-4000-8000-000000000002"}
    assert client.post("/driver/C-04/deliveries", json=_record(nxt, "C-04"), headers=d).status_code == 204
    assert client.post("/driver/C-04/deliveries", json=_record(nxt, "C-04"), headers=d).status_code == 204  # not "already delivered"


def test_old_repeat_keys_are_cleared_without_failing_the_request(client, monkeypatch):
    """The clean-up runs on about 1 request in 100; forced here so it is checked on every database, every run."""
    from app import store
    old = "once:2000-01-01:a1b2c3d4-0000-4000-8000-00000000dead"
    client.app.state.service.store.cache_put(old, "pending")
    monkeypatch.setattr(store.random, "random", lambda: 0.0)
    r = client.post("/driver/C-04/problems", json={"kind": "other", "note": "Mirror"}, headers={"Idempotency-Key": "a1b2c3d4-0000-4000-8000-000000000003"})
    assert r.status_code == 201
    assert client.app.state.service.store.cache_get(old) is None


def test_records_sent_late_keep_the_time_they_happened(client):
    route = client.get("/driver/C-04/route").json()
    nxt = next(s for s in route["stops"] if s["status"] == "next")
    assert client.post("/driver/C-04/deliveries", json={**_record(nxt, "C-04"), "at": "08:20"}).status_code == 204
    done = next(s for s in client.get("/driver/C-04/route").json()["stops"] if s["orderId"] == nxt["orderId"])
    assert done["deliveredAt"] == "08:20"
    later = next(s for s in client.get("/driver/C-04/route").json()["stops"] if s["status"] == "next")
    assert client.post("/driver/C-04/deliveries", json={**_record(later, "C-04"), "at": "23:00"}).status_code == 204  # in the future: server time
    assert next(s for s in client.get("/driver/C-04/route").json()["stops"] if s["orderId"] == later["orderId"])["deliveredAt"] == "08:42"


# ---------------- Collecting goods elsewhere, and depots
def _pickup_order(c, shop, drop, pickup, items, start="09:00", end="13:00"):
    day = c.get("/meta").json()["date"]
    r = c.post("/orders", json={"shop": shop, "pickup": pickup, "drop": drop, "items": items, "deliverFrom": start, "deliverUntil": end, "packedOn": day})
    assert r.status_code == 201, r.text
    return r.json()


def test_goods_from_another_address_are_collected_first_by_the_same_truck(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    order = _pickup_order(empty, "Hotel", "Koramangala", "KR Market", [_item(empty, "Curd (dahi)", 20)])
    assert order["pickupPosition"] is not None and order["pickupFound"]
    route = empty.get("/driver/C-01/route").json()
    kinds = [(s["kind"], s["orderId"]) for s in route["stops"]]
    assert kinds == [("collect", order["id"]), ("drop", order["id"])]
    assert not route["needsLoading"]  # nothing is loaded at the depot
    collect, drop = route["stops"]
    r = empty.post("/driver/C-01/deliveries", json=_record(drop, "C-01"))
    assert r.status_code == 409 and "Collect" in r.json()["detail"]
    assert empty.post("/driver/C-01/deliveries", json=_record(collect, "C-01")).status_code == 204
    assert empty.post("/driver/C-01/deliveries", json=_record(drop, "C-01")).status_code == 204
    assert [d["shop"] for d in empty.get("/history/today").json()["delivered"]] == ["Hotel"]  # one delivery, not two
    assert empty.get("/summary").json()["delivered"] == "1 of 1"


def test_room_freed_by_drops_is_used_for_collections(empty):
    """A 30-crate truck drops 25 crates loaded at the depot, then collects 20 elsewhere: never more than 25 on board."""
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 30, "driver": "D"})
    _order(empty, "Depot shop", "Peenya", [_item(empty, "Shimla apples", 25)], start="06:00", end="09:00")
    _pickup_order(empty, "Late shop", "Hebbal", "Yelahanka", [_item(empty, "Toned milk (packet)", 400)], start="09:00", end="14:00")  # 20 crates
    plan = empty.get("/plan").json()
    assert plan["unplanned"] == [] and len(plan["routes"]) == 1
    order = [(s["kind"], s["shop"]) for s in plan["routes"][0]["stops"]]
    assert order.index(("drop", "Depot shop")) < order.index(("collect", "Late shop")) < order.index(("drop", "Late shop"))


def test_a_pick_up_address_that_cannot_be_found_is_explained(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    order = _pickup_order(empty, "Hotel", "Koramangala", "Nowhere-at-all 99999", [_item(empty, "Curd (dahi)", 5)])
    assert not order["pickupFound"]
    assert any("pick-up address" in u for u in empty.get("/plan").json()["unplanned"])


def test_a_supplier_that_cannot_hand_over_moves_with_its_drop(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "Depot shop", "Hebbal", [_item(empty, "Curd (dahi)", 5)], start="06:00", end="16:00")
    _pickup_order(empty, "Hotel", "Koramangala", "KR Market", [_item(empty, "Toned milk (packet)", 40)], start="06:00", end="16:00")
    assert empty.post("/driver/C-01/loading", json={"doorSeconds": 60, "stopsLoaded": 1}).status_code == 204
    stops = empty.get("/driver/C-01/route").json()["stops"]
    if stops[0]["kind"] != "collect":  # make the collection the next stop
        _svc(empty).move_stop(StopMove(from_truck="C-01", stop_id=stops[0]["stopId"], to_truck="C-01", to_position=3))
    p = empty.post("/driver/C-01/problems", json={"kind": "cannot-deliver", "note": "Supplier closed"}).json()
    assert "collect the goods for Hotel" in p["summary"]
    after = [(s["kind"], s["shop"]) for s in empty.get("/driver/C-01/route").json()["stops"]]
    assert after[-2:] == [("collect", "Hotel"), ("drop", "Hotel")]
    assert empty.post(f"/problems/{p['id']}/choose", json={"optionId": "return"}).status_code == 200
    assert [s["shop"] for s in empty.get("/driver/C-01/route").json()["stops"]] == ["Depot shop"]


def test_trucks_start_and_end_at_their_own_depot(empty):
    assert empty.post("/trucks", json={"id": "M-01", "type": "chilled", "capacity": 100, "driver": "D", "base": "Yelahanka"}).status_code == 201
    assert empty.post("/trucks", json={"id": "X-01", "type": "chilled", "capacity": 100, "driver": "D", "base": "Nowhere-at-all 99999"}).status_code == 409
    _order(empty, "Shop", "Hebbal", [_item(empty, "Curd (dahi)", 5)])
    plan = empty.get("/plan").json()
    yelahanka = geo._known_area("yelahanka")
    route = plan["routes"][0]
    assert route["base"] == "Yelahanka" and tuple(route["driven"][0] if route["driven"] else route["remaining"][0]) == yelahanka
    assert [b["name"] for b in plan["bases"]][1:] == ["Yelahanka"]


def test_old_days_and_their_signatures_are_deleted_after_the_keeping_time(client, monkeypatch):
    svc = _svc(client)
    from app.models import HistoryDay, Signature
    old = HistoryDay(id="2020-01-01-aaaaaa", date="2020-01-01", label="Old", delivered=[], not_delivered=[], problems=[], km=0, cost=0)
    svc.store.put("history", old.id, old)
    svc.store.put("history-signatures", f"{old.id}:C-01:d01", Signature(shop="S", received_by="R", time="08:00", image=SIGNATURE))
    _choose_open_problems(client)
    client.post("/plan/rebuild")  # files today, and tidies up
    assert svc.store.get_raw("history", old.id) is None and svc.store.get_raw("history-signatures", f"{old.id}:C-01:d01") is None
    assert client.get("/history").json()  # today's filing is kept


def test_traffic_uses_the_depot_city_or_the_default(monkeypatch):
    geo._factors.cache_clear()
    monkeypatch.setattr(config, "CITY", "Chennai")
    assert geo.traffic_factor(11 * 60) > 1
    geo._factors.cache_clear()


def test_depot_goods_are_loaded_only_by_trucks_based_there(empty):
    empty.post("/trucks", json={"id": "Y-01", "type": "chilled", "capacity": 100, "driver": "D", "base": "Yelahanka"})
    _order(empty, "Shop", "Hebbal", [_item(empty, "Curd (dahi)", 5)])  # at the main depot (Peenya)
    route = empty.get("/driver/Y-01/route").json()
    assert [(s["kind"], s["shop"]) for s in route["stops"]] == [("collect", "Shop"), ("drop", "Shop")]
    assert route["stops"][0]["address"].lower().startswith("peenya")  # it goes to the main depot for them
    # Goods at Yelahanka itself are loaded there, by the truck based there.
    day = empty.get("/meta").json()["date"]
    empty.post("/orders", json={"shop": "Near", "pickup": "Yelahanka", "drop": "Jakkur", "items": [_item(empty, "Butter", 5)], "deliverFrom": "09:00", "deliverUntil": "15:00", "packedOn": day})
    kinds = {(s["kind"], s["shop"]) for s in empty.get("/driver/Y-01/route").json()["stops"]}
    assert ("drop", "Near") in kinds and ("collect", "Near") not in kinds


def test_collecting_waits_for_loading_at_the_depot(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "A", "Hebbal", [_item(empty, "Curd (dahi)", 5)])
    _pickup_order(empty, "B", "Jayanagar", "KR Market", [_item(empty, "Butter", 5)])
    collect = next(s for s in empty.get("/driver/C-01/route").json()["stops"] if s["kind"] == "collect")
    r = empty.post("/driver/C-01/deliveries", json=_record(collect, "C-01"))
    assert r.status_code == 409 and "Load the truck" in r.json()["detail"]
    empty.post("/driver/C-01/loading", json={"doorSeconds": 60, "stopsLoaded": 1})
    assert empty.post("/driver/C-01/deliveries", json=_record(collect, "C-01")).status_code == 204


def test_a_change_being_made_is_not_made_again_meanwhile(client):
    svc = _svc(client)
    assert svc.store.once_reserve("office:owner:k-0000-0001")  # keys are kept per sign-in; here the owner (no password locally)
    r = client.post("/driver/C-04/problems", json={"kind": "other"}, headers={"Idempotency-Key": "k-0000-0001"})
    assert r.status_code == 409 and "already" in r.json()["detail"]
    svc.store.once_release("office:owner:k-0000-0001")
    assert client.post("/driver/C-04/problems", json={"kind": "other"}, headers={"Idempotency-Key": "k-0000-0001"}).status_code == 201


# ---------------- Night deliveries
def test_night_deliveries_across_midnight_are_planned_in_one_operating_day(empty, monkeypatch):
    monkeypatch.setattr(config, "FIXED_CLOCK", "14:00")
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "Night hotel", "Indiranagar", [_item(empty, "Toned milk (packet)", 40)], start="23:00", end="02:00")
    _order(empty, "Late cafe", "Koramangala", [_item(empty, "Curd (dahi)", 5)], start="22:00", end="23:30")
    route = empty.get("/plan").json()["routes"][0]
    etas = {s["shop"]: s["eta"] for s in route["stops"]}
    assert [s["shop"] for s in route["stops"]] == ["Late cafe", "Night hotel"]
    assert "22:00" <= etas["Late cafe"] <= "23:30" and (etas["Night hotel"] >= "23:00" or etas["Night hotel"] <= "02:00")
    assert not any(s["late"] for s in route["stops"])
    # It leaves in the evening, not at the morning dispatch time, so the driver's day stays within the limits.
    sched_start = _svc(empty).stored_plan().routes[0].start_minute
    assert sched_start >= 19 * 60


def test_a_window_cannot_cross_the_start_of_the_next_day(empty):
    day = empty.get("/meta").json()["date"]
    r = empty.post("/orders", json={"shop": "S", "pickup": "Peenya depot", "drop": "Hebbal", "items": [_item(empty, "Curd (dahi)", 1)],
                                    "deliverFrom": "03:00", "deliverUntil": "05:00", "packedOn": day})
    assert r.status_code == 422 and "04:00" in r.text


def test_after_midnight_still_belongs_to_the_night_shift(monkeypatch):
    monkeypatch.setattr(config, "FIXED_CLOCK", "00:05")
    from app.service import phone_time
    assert live.now_minute() == 24 * 60 + 5 and phone_time("23:58") == 23 * 60 + 58  # a reading from before midnight keeps its time
    assert geo.traffic_factor(live.now_minute()) < geo.traffic_factor(18 * 60)  # night roads are quicker


def test_goods_are_collected_within_the_suppliers_hours(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    day = empty.get("/meta").json()["date"]
    r = empty.post("/orders", json={"shop": "Hotel", "pickup": "KR Market", "drop": "Koramangala", "items": [_item(empty, "Curd (dahi)", 5)],
                                    "deliverFrom": "09:00", "deliverUntil": "17:00", "packedOn": day, "collectFrom": "12:00", "collectUntil": "13:00"})
    assert r.status_code == 201
    collect, drop = empty.get("/driver/C-01/route").json()["stops"]
    assert collect["kind"] == "collect" and "12:00" <= collect["eta"] <= "13:00" and (collect["windowFrom"], collect["windowUntil"]) == ("12:00", "13:00")
    assert drop["eta"] > collect["eta"]
    bad = empty.post("/orders", json={"shop": "H2", "pickup": "KR Market", "drop": "Koramangala", "items": [_item(empty, "Curd (dahi)", 5)],
                                      "deliverFrom": "09:00", "deliverUntil": "11:00", "packedOn": day, "collectFrom": "12:00"})
    assert bad.status_code == 422 and "only be collected after" in bad.text


def test_a_truck_can_be_changed_but_not_while_it_carries_goods(client):
    t = next(t for t in client.get("/trucks").json() if t["id"] == "C-05")
    changed = client.put("/trucks/C-05", json={"id": "C-05", "type": t["type"], "capacity": t["capacity"] + 10, "driver": "New driver", "spare": t["spare"]})
    assert changed.status_code == 200 and changed.json()["capacity"] == t["capacity"] + 10 and changed.json()["availableToday"] == t["availableToday"]
    out = next(t for t in client.get("/trucks").json() if t["id"] == "C-04")
    body = {"id": "C-04", "type": out["type"], "capacity": out["capacity"], "driver": out["driver"], "spare": out["spare"]}
    assert client.put("/trucks/C-04", json={**body, "capacity": out["capacity"] + 50}).status_code == 409
    assert client.put("/trucks/C-04", json={**body, "driver": "Relief driver"}).status_code == 200
    assert client.put("/trucks/C-04", json={**body, "id": "C-99"}).status_code == 409


def test_each_filed_day_keeps_its_temperature_log(client):
    client.post("/driver/C-04/temperature", json={"tempC": 3.0})
    _choose_open_problems(client)
    client.post("/plan/rebuild")
    filed = client.get("/history").json()[0]
    log = next(t for t in filed["temperatures"] if t["truckId"] == "C-04")
    assert log["readings"][-1]["tempC"] == 3.0 and log["maxTemp"] >= log["setTemp"]


def test_the_database_shape_is_versioned_and_updated_once(tmp_path):
    from app import store as store_module
    s = Store(str(tmp_path / "m.db"), url="")
    versions = [r[0] for r in s._run("SELECT version FROM schema_version ORDER BY version", (), "all")]
    assert versions == [v for v, _, _ in store_module.MIGRATIONS]
    assert s.migrate() == versions[-1] and len(s._run("SELECT version FROM schema_version", (), "all")) == len(versions)  # running again changes nothing
    Store(str(tmp_path / "m.db"), url="")  # a second copy of the server starting on the same database
    assert len(s._run("SELECT version FROM schema_version", (), "all")) == len(versions)


def test_the_history_is_read_a_few_days_at_a_time(empty):
    """Only the days asked for are read: newest first, the next ones after the last shown, from a date, or those mentioning a shop."""
    from app.models import HistoryDay
    svc = _svc(empty)
    for n in range(1, 13):
        day = f"2026-10-{n:02d}"
        shop = "Fresh_Mart 100%" if n == 3 else f"Shop {n}"  # LIKE's own wildcards must be searched for as plain text
        svc.store.put("history", f"{day}-abc{n:03d}", HistoryDay(id=f"{day}-abc{n:03d}", date=day, label=shop, delivered=[], not_delivered=[f"{shop} (Milk)"], problems=[], km=0, cost=0))
    first = empty.get("/history").json()
    assert [d["date"] for d in first] == [f"2026-10-{n:02d}" for n in range(12, 2, -1)]  # ten, newest first
    more = empty.get(f"/history?before={first[-1]['id']}").json()
    assert [d["date"] for d in more] == ["2026-10-02", "2026-10-01"]
    assert [d["date"] for d in empty.get("/history?until=2026-10-05&limit=2").json()] == ["2026-10-05", "2026-10-04"]
    assert [d["date"] for d in empty.get("/history?search=fresh_mart 100%").json()] == ["2026-10-03"]
    assert empty.get("/history?search=fresh%25mart").json() == []  # "%" is not a wildcard
    assert empty.get("/history?limit=500").status_code == 422
