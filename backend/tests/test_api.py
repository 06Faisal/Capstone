"""The whole day through the API, as the two apps use it."""
from app import live, planner
from tests.sample_day import SIGNATURE


def test_reference_data(client):
    meta = client.get("/meta").json()
    assert "vials" in meta["units"] and "vaccines and medicines" in meta["categories"]
    assert {t["id"] for t in meta["truckTypes"]} == {"chilled", "cool", "frozen"}
    names = [p["name"] for p in client.get("/products").json()]
    assert "Covishield (COVID-19 vaccine)" in names and len(names) == len(set(names))


def test_new_product_is_kept(client):
    p = {"name": "Rotavirus vaccine", "category": "vaccines and medicines", "storageMinC": 2, "storageMaxC": 8, "halfLifeHours": 4320, "defaultUnit": "vials"}
    assert client.post("/products", json=p).status_code == 201
    assert any(x["name"] == "Rotavirus vaccine" for x in client.get("/products").json())
    bad = {**p, "name": "Bad", "storageMinC": 9}
    assert client.post("/products", json=bad).status_code == 422


def test_demo_plan_respects_the_rules(client):
    plan = client.get("/plan").json()
    trucks = {t["id"]: t for t in client.get("/trucks").json()}
    orders = {o["id"]: o for o in client.get("/orders").json()}
    assert plan["unplanned"] == []
    seen = []
    for r in plan["routes"]:
        load = 0.0
        for s in r["stops"]:
            seen.append((s["orderId"], r["truckType"], tuple(sorted(x["name"] for x in s["items"]))))
            for it in orders[s["orderId"]]["items"]:
                if it["product"] in {x["name"] for x in s["items"]}:
                    assert planner.catalogue.truck_type_for(it["storageMinC"], it["storageMaxC"]) == r["truckType"]
                    load += it["quantity"] * planner.config.LOAD_PER_UNIT[it["unit"]]
        assert load <= trucks[r["truckId"]]["capacity"]
        cats = {orders[s["orderId"]]["items"][0]["category"] for s in r["stops"]}
        assert not ({"fish and seafood", "dairy"} <= cats)
    assert len(seen) == len(set(seen)) and len({x[0] for x in seen}) == 26  # every delivery, each part exactly once


def test_breakdown_options_and_choice(client):
    plan = client.get("/plan").json()
    c03 = next(r for r in plan["routes"] if r["truckId"] == "C-03")
    assert c03["status"] == "Broken down"
    waiting = [s for s in c03["stops"] if s["status"] == "waiting"]
    assert waiting and all(s["eta"] == "Waiting" for s in waiting)

    problem = client.get("/problems").json()[0]
    ids = [o["id"] for o in problem["options"]]
    assert set(ids) == {"wait", "spare", "spare-best"}
    best = problem["options"][0]
    # No prices entered: no ₹ amounts, the options are compared by distance, lateness and freshness.
    assert best["recommended"] and all(o["estimatedCost"] is None for o in problem["options"])
    assert all("₹" not in o["note"] for o in problem["options"]) and "best balance" in best["note"]
    assert all(o["note"].startswith(("Compared with the best", "About the same")) for o in problem["options"][1:])
    wait = next(o for o in problem["options"] if o["id"] == "wait")
    assert wait["onTime"].startswith("0 of")

    chosen = client.post(f"/problems/{problem['id']}/choose", json={"optionId": "spare"}).json()
    assert chosen["chosenOptionId"] == "spare"
    assert client.post(f"/problems/{problem['id']}/choose", json={"optionId": "wait"}).status_code == 409
    plan = client.get("/plan").json()
    spare = next(r for r in plan["routes"] if r["truckId"] == "C-05")
    assert {s["orderId"] for s in spare["stops"]} == {s["orderId"] for s in waiting}
    assert next(r for r in plan["routes"] if r["truckId"] == "C-03")["stops"] == [s for s in c03["stops"] if s["status"] == "done"]
    events = client.get("/summary").json()["events"]
    assert any("Send the spare truck" in e["detail"] for e in events)


def test_driver_day(client):
    route = client.get("/driver/C-02/route").json()
    nxt = next(s for s in route["stops"] if s["status"] == "next")
    assert route["loadedAt"]  # loaded in the sample morning
    assert client.post("/driver/C-02/loading", json={"doorSeconds": 900, "stopsLoaded": len(route["stops"])}).status_code == 409  # only once
    record = {"truckId": "C-02", "stopId": nxt["stopId"], "doorSeconds": 400, "receivedBy": "Shop owner", "damaged": False,
              "delivered": [{"name": i["name"], "delivered": i["quantity"] - 1, "expected": i["quantity"], "unit": i["unit"]} for i in nxt["items"]]}
    assert client.post("/driver/C-02/deliveries", json=record).status_code == 422  # the receiver must sign
    assert client.post("/driver/C-02/deliveries", json={**record, "signature": "data:image/svg+xml;base64,PHN2Zz4="}).status_code == 422
    assert client.post("/driver/C-02/deliveries", json={**record, "signature": SIGNATURE}).status_code == 204
    after = client.get("/driver/C-02/route").json()
    done = next(s for s in after["stops"] if s["number"] == nxt["number"])
    assert done["status"] == "done" and done["signed"] and done["receivedBy"] == "Shop owner"
    sig = client.get(f"/signatures/C-02/{done['orderId']}").json()
    assert sig["image"] == SIGNATURE and sig["receivedBy"] == "Shop owner"
    assert "signature" not in str(client.get("/plan").json()).lower() or SIGNATURE not in str(client.get("/plan").json())
    doors = client.get("/driver/C-02/doors").json()
    assert doors[0]["place"].startswith("Loading") and any(d["minutes"] == 7 for d in doors)
    assert any("received less" in e["title"] for e in client.get("/summary").json()["events"])
    assert client.get("/driver/NOPE/route").status_code == 404


def test_driver_reports_cooling_and_traffic(client):
    p = client.post("/driver/F-01/problems", json={"kind": "cooling", "note": "compressor noise"}).json()
    assert {o["id"] for o in p["options"]} == {"keep", "reorder"} and "compressor noise" in p["summary"]
    assert next(r for r in client.get("/plan").json()["routes"] if r["truckId"] == "F-01")["status"] == "Cooling failed"
    t = client.post("/driver/C-04/problems", json={"kind": "traffic"}).json()
    assert {o["id"] for o in t["options"]} == {"keep", "reorder"}
    note = client.post("/driver/C-04/problems", json={"kind": "other", "note": "Mirror broken"}).json()
    assert note["options"] == [] and any(e["title"] == note["title"] for e in client.get("/summary").json()["events"])


def test_office_changes_rebuild_the_plan(empty):
    c = empty
    assert c.get("/plan").json()["routes"] == []
    assert c.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "Ravi"}).status_code == 201
    assert c.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "Ravi"}).status_code == 409
    item = {"product": "Covishield (COVID-19 vaccine)", "category": "vaccines and medicines", "quantity": 2000, "unit": "vials", "halfLifeHours": 4320,
            "storageMinC": 2, "storageMaxC": 8, "source": "list"}
    order = {"shop": "PHC Jayanagar", "pickup": "Peenya depot", "drop": "11th Main, Jayanagar", "items": [item], "deliverFrom": "09:00", "deliverUntil": "12:00", "packedOn": "2026-11-01"}
    created = c.post("/orders", json=order).json()
    assert created["position"] is not None
    plan = c.get("/plan").json()
    assert [s["shop"] for s in plan["routes"][0]["stops"]] == ["PHC Jayanagar"]
    frozen = {**order, "shop": "Ice", "items": [{**item, "product": "Ice cream", "category": "frozen food", "unit": "litres", "quantity": 10, "storageMinC": -25, "storageMaxC": -18}]}
    c.post("/orders", json=frozen)
    assert any("no frozen truck" in u for u in c.get("/plan").json()["unplanned"])
    assert c.post("/orders", json={**order, "deliverFrom": "12:00", "deliverUntil": "09:00"}).status_code == 422
    assert c.delete(f"/orders/{created['id']}").status_code == 204
    assert c.delete(f"/orders/{created['id']}").status_code == 404
    assert c.post("/trucks/C-01/available", json={"available": False}).status_code == 204
    assert c.get("/plan").json()["routes"] == []
    assert c.delete("/trucks/C-01").status_code == 204 and c.get("/trucks").json() == []
    assert c.delete("/trucks/C-01").status_code == 404


def test_changes_after_the_day_started_wait_for_the_office(client):
    order = {"shop": "Late order", "pickup": "Peenya depot", "drop": "Hebbal", "deliverFrom": "10:00", "deliverUntil": "13:00", "packedOn": live.today().isoformat(),  # today, so the eggs are always fresh
             "items": [{"product": "Eggs", "category": "eggs", "quantity": 10, "unit": "trays", "halfLifeHours": 480, "storageMinC": 4, "storageMaxC": 8}]}
    before = client.get("/plan").json()
    client.post("/orders", json=order)
    after = client.get("/plan").json()
    assert after["outdated"] and [r["truckId"] for r in after["routes"]] == [r["truckId"] for r in before["routes"]]
    problem = client.get("/problems").json()[0]  # the breakdown is still waiting for a decision
    refused = client.post("/plan/rebuild")
    assert refused.status_code == 409 and "Problems screen" in refused.json()["detail"]
    client.post(f"/problems/{problem['id']}/choose", json={"optionId": "spare"})
    fresh = client.post("/plan/rebuild").json()
    assert not fresh["outdated"] and any(s["shop"] == "Late order" for r in fresh["routes"] for s in r["stops"])
    assert client.get("/problems").json() == []


def test_risk_score_is_shown_and_flags_long_trips(client):
    plan = client.get("/plan").json()
    stops = [s for r in plan["routes"] for s in r["stops"]]
    assert all(s["risk"] >= 0 for s in stops)
    assert all(s["risky"] == (s["risk"] >= planner.config.RISK_LIMIT and s["status"] != "done") for s in stops)
    fish = [s for s in stops if any(it["name"] in ("Rohu fish", "Pomfret", "Prawns") for it in s["items"])]
    frozen = [s for s in stops if any(it["name"] == "Ice cream" for it in s["items"])]
    assert max(s["risk"] for s in fish) > max(s["risk"] for s in frozen)  # fish spoils far faster than ice cream


def test_normal_temperature_reading_is_kept(client):
    normal = client.get("/driver/C-01/route").json()["maxTemp"] - 0.5  # within what the goods on board accept
    result = client.post("/driver/C-01/temperature", json={"tempC": normal}).json()
    assert result == {"tooWarm": False, "problem": None}
    route = client.get("/driver/C-01/route").json()
    assert route["readings"][0] == {"time": "08:42", "tempC": normal, "tooWarm": False}
    assert route["cargoTemp"] == normal


def test_warm_reading_raises_a_cooling_problem_once_and_lowers_freshness(client):
    before = client.get("/driver/C-02/route").json()
    result = client.post("/driver/C-02/temperature", json={"tempC": 11}).json()
    assert result["tooWarm"] and result["problem"]["kind"] == "cooling" and "11 °C" in result["problem"]["summary"]
    again = client.post("/driver/C-02/temperature", json={"tempC": 12}).json()
    assert again == {"tooWarm": True, "problem": None}  # no second problem while one is open
    after = client.get("/driver/C-02/route").json()
    assert after["status"] == "Cooling failed" and after["readings"][0]["tooWarm"]
    order = {"Good": 2, "OK": 1, "Watch": 0}
    assert sum(order[s["freshness"]] for s in after["stops"]) <= sum(order[s["freshness"]] for s in before["stops"])


def test_temperature_reading_is_checked(client):
    assert client.post("/driver/C-01/temperature", json={"tempC": 500}).status_code == 422
    assert client.post("/driver/NOPE/temperature", json={"tempC": 3}).status_code == 404


def _item(client, name, qty):
    p = next(x for x in client.get("/products").json() if x["name"] == name)
    return {"product": name, "category": p["category"], "quantity": qty, "unit": p["defaultUnit"], "halfLifeHours": p["halfLifeHours"],
            "storageMinC": p["storageMinC"], "storageMaxC": p["storageMaxC"]}


def _order(client, shop, drop, items, packed=None, start="07:00", end="12:00"):
    day = packed or client.get("/meta").json()["date"]
    assert client.post("/orders", json={"shop": shop, "pickup": "Peenya", "drop": drop, "items": items, "deliverFrom": start, "deliverUntil": end, "packedOn": day}).status_code == 201


def test_plan_explains_what_cannot_go(empty):
    import datetime as dt
    for t in ("C-01", "C-02"):
        empty.post("/trucks", json={"id": t, "type": "chilled", "capacity": 100, "driver": "D"})
    old = (dt.date.fromisoformat(empty.get("/meta").json()["date"]) - dt.timedelta(days=4)).isoformat()
    _order(empty, "Big", "Jayanagar", [_item(empty, "Toned milk (packet)", 5000)])
    _order(empty, "Old", "Hebbal", [_item(empty, "Pomfret", 20)], packed=old)
    _order(empty, "Late", "Electronic City", [_item(empty, "Curd (dahi)", 5)], start="06:05", end="06:20")
    _order(empty, "Mixed", "Koramangala", [_item(empty, "Shimla apples", 5), _item(empty, "Spinach (palak)", 5)])
    plan = empty.get("/plan").json()
    reasons = " ".join(plan["unplanned"])
    assert "Big: Toned milk (packet) takes 250 crates" in reasons and "biggest" in reasons
    assert any(x["shop"] == "Old" and x["product"] == "Pomfret" for x in plan["stale"])
    stops = {(s["shop"], s["items"][0]["name"]): (r["truckId"], s) for r in plan["routes"] for s in r["stops"]}
    assert stops[("Late", "Curd (dahi)")][1]["late"]
    assert stops[("Mixed", "Shimla apples")][0] != stops[("Mixed", "Spinach (palak)")][0]  # kept apart even inside one delivery


def test_cargo_temperature_follows_the_reading_after_a_failure(client):
    client.post("/driver/F-01/temperature", json={"tempC": -5})
    route = client.get("/driver/F-01/route").json()
    assert route["status"] == "Cooling failed" and route["cargoTemp"] == -5


def test_an_order_can_be_edited(client):
    order = next(o for o in client.get("/orders").json() if not o["deliveredAt"])
    body = {k: order[k] for k in ("shop", "pickup", "drop", "items", "deliverFrom", "deliverUntil", "packedOn")}
    body.update(shop="Metro Fresh Superstore", deliverUntil="13:00")
    changed = client.put(f"/orders/{order['id']}", json=body).json()
    assert changed["id"] == order["id"] and changed["shop"] == "Metro Fresh Superstore" and changed["position"] == order["position"]
    assert client.put("/orders/nope", json=body).status_code == 404
    assert client.put(f"/orders/{order['id']}", json={**body, "deliverFrom": "14:00"}).status_code == 422


def test_stale_goods_are_held_back_until_the_office_says_deliver_anyway(empty):
    import datetime as dt
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    old = (dt.date.fromisoformat(empty.get("/meta").json()["date"]) - dt.timedelta(days=4)).isoformat()
    _order(empty, "Old", "Hebbal", [_item(empty, "Pomfret", 20)], packed=old)
    plan = empty.get("/plan").json()
    assert plan["routes"] == [] and plan["stale"][0]["shop"] == "Old" and not plan["stale"][0]["planned"]
    assert 0.5 < plan["stale"][0]["freshness"] < 0.7
    order = empty.get("/orders").json()[0]
    body = {k: order[k] for k in ("shop", "pickup", "drop", "items", "deliverFrom", "deliverUntil", "packedOn")}
    empty.put(f"/orders/{order['id']}", json={**body, "deliverAnyway": True})
    plan = empty.get("/plan").json()
    assert plan["stale"][0]["planned"] and plan["routes"][0]["stops"][0]["shop"] == "Old"


def test_report_after_every_delivery_is_only_recorded(client):
    route = client.get("/driver/K-01/route").json()
    assert all(s["status"] == "done" for s in route["stops"])  # K-01 delivered its only stop in the sample morning
    problem = client.post("/driver/K-01/problems", json={"kind": "breakdown", "note": ""}).json()
    assert problem["options"] == [] and "nothing to re-plan" in problem["summary"]
    assert client.get("/driver/K-01/route").json()["status"] != "Broken down"
    assert any(e["title"] == problem["title"] for e in client.get("/summary").json()["events"])


def test_phone_gps_moves_the_truck_on_the_map(client):
    before = client.get("/plan").json()
    c01 = next(r for r in before["routes"] if r["truckId"] == "C-01")
    assert c01["gps"] is None
    assert client.post("/driver/C-01/position", json={"lat": 12.9352, "lng": 77.6245, "accuracyM": 12}).status_code == 204
    after = next(r for r in client.get("/plan").json()["routes"] if r["truckId"] == "C-01")
    assert after["position"] == [12.9352, 77.6245] and after["gps"]["fresh"] and after["gps"]["time"] == "08:42"
    assert client.post("/driver/C-01/position", json={"lat": 120, "lng": 77}).status_code == 422
    assert client.post("/driver/NOPE/position", json={"lat": 12, "lng": 77}).status_code == 404


def test_replanning_files_the_day_in_the_history_and_never_plans_delivered_orders_again(client):
    before = client.get("/orders").json()
    delivered = [o for o in before if o["deliveredAt"]]
    assert delivered and all(o["truckIds"] for o in delivered)
    one = delivered[0]
    body = {k: one[k] for k in ("shop", "pickup", "drop", "items", "deliverFrom", "deliverUntil", "packedOn")}
    assert client.put(f"/orders/{one['id']}", json=body).status_code == 409  # a delivered order cannot change
    assert client.delete(f"/orders/{one['id']}").status_code == 409
    today = client.get("/history/today").json()
    assert today["id"] == "today" and {d["orderId"] for d in today["delivered"]} >= {o["id"] for o in delivered}
    breakdown = client.get("/problems").json()[0]
    client.post(f"/problems/{breakdown['id']}/choose", json={"optionId": "wait"})
    assert client.post("/plan/rebuild").status_code == 200
    history = client.get("/history").json()
    assert len(history) == 1 and "planned again" in history[0]["label"]
    day = history[0]
    assert {d["orderId"] for d in day["delivered"]} >= {o["id"] for o in delivered}
    assert all(d["signed"] and d["receivedBy"] for d in day["delivered"]) and day["notDelivered"]
    assert any("broke down" in p["title"] and "Wait" in p["outcome"] for p in day["problems"])
    d = day["delivered"][0]
    assert client.get(f"/history/{day['id']}/signatures/{d['truckId']}/{d['orderId']}").json()["image"].startswith("data:image/png")
    after = client.get("/orders").json()
    assert not ({o["id"] for o in delivered} & {o["id"] for o in after})  # delivered orders left the list
    planned = {s["orderId"] for r in client.get("/plan").json()["routes"] for s in r["stops"]}
    assert not ({o["id"] for o in delivered} & planned)


def test_no_delivery_problems_once_everything_is_delivered(client):
    assert client.post("/driver/K-01/problems", json={"kind": "cannot-deliver", "note": ""}).status_code == 409
    assert client.post("/driver/K-01/problems", json={"kind": "cooling", "note": ""}).status_code == 409
    assert client.post("/driver/K-01/problems", json={"kind": "other", "note": "Tyre puncture on the way back"}).status_code == 201


def test_nothing_is_delivered_before_the_truck_is_loaded(empty):
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "Shop", "Hebbal", [_item(empty, "Curd (dahi)", 10)])
    route = empty.get("/driver/C-01/route").json()
    assert route["loadedAt"] is None and route["needsLoading"]
    body = {"truckId": "C-01", "stopId": route["stops"][0]["stopId"], "doorSeconds": 60, "receivedBy": "R", "signature": SIGNATURE,
            "delivered": [{"name": "Curd (dahi)", "delivered": 10, "expected": 10, "unit": "kg"}]}
    r = empty.post("/driver/C-01/deliveries", json=body)
    assert r.status_code == 409 and "Load the truck" in r.json()["detail"]
    assert empty.post("/driver/C-01/loading", json={"doorSeconds": 300, "stopsLoaded": 1}).status_code == 204
    assert empty.post("/driver/C-01/deliveries", json=body).status_code == 204
    assert empty.post("/driver/C-01/deliveries", json=body).status_code == 409  # not twice


def test_the_office_can_move_stops_but_not_break_the_rules(empty):
    for t, typ in (("C-01", "chilled"), ("C-02", "chilled"), ("F-01", "frozen")):
        empty.post("/trucks", json={"id": t, "type": typ, "capacity": 60, "driver": "D"})
    _order(empty, "Dairy", "Hebbal", [_item(empty, "Curd (dahi)", 100)])
    _order(empty, "Fish", "Jayanagar", [_item(empty, "Rohu fish", 100)])
    _order(empty, "Greens", "Koramangala", [_item(empty, "Spinach (palak)", 10)])
    _order(empty, "Ice", "Indiranagar", [_item(empty, "Ice cream", 100)])
    plan = empty.get("/plan").json()
    where = {s["shop"]: (r["truckId"], s["stopId"]) for r in plan["routes"] for s in r["stops"]}
    fish_truck = where["Fish"][0]
    dairy_truck = where["Dairy"][0]
    assert fish_truck != dairy_truck
    move = lambda shop, to, pos=1: empty.post("/plan/move", json={"fromTruck": where[shop][0], "stopId": where[shop][1], "toTruck": to, "toPosition": pos})  # noqa: E731
    r = move("Fish", dairy_truck)
    assert r.status_code == 409 and "cannot share" in r.json()["detail"]  # raw fish and dairy
    assert move("Ice", dairy_truck).status_code == 409  # needs a frozen truck
    g_truck = where["Greens"][0]
    other = "C-02" if g_truck == "C-01" else "C-01"
    moved = move("Greens", other, 1)
    if other in (dairy_truck, fish_truck) and moved.status_code == 409:
        return  # the other truck is full or carries something greens cannot travel with: refused with a reason
    assert moved.status_code == 200
    after = {s["shop"]: r["truckId"] for r in moved.json()["routes"] for s in r["stops"]}
    assert after["Greens"] == other
    assert any("moved to" in e["title"] for e in empty.get("/summary").json()["events"])
