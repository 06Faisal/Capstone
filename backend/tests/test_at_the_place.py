"""Loading, collecting and delivering are recorded only where they happen, unless the office allows it."""
import pytest

from tests.test_api import _item, _order
from tests.test_day_logic import _at, _record

FAR = {"lat": 13.10, "lng": 77.40, "accuracyM": 15}  # outside the city, far from every depot and shop


def _here(place, accuracy=15):
    return {"lat": place[0], "lng": place[1], "accuracyM": accuracy}


@pytest.fixture
def day(empty, at_the_place):
    """One truck with two deliveries, planned at dawn."""
    empty.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 100, "driver": "D"})
    _order(empty, "First", "Hebbal", [_item(empty, "Curd (dahi)", 10)], start="06:00", end="12:00")
    _order(empty, "Second", "Yelahanka", [_item(empty, "Toned milk (packet)", 10)], start="06:00", end="12:00")
    with _at("05:00"):
        route = empty.get("/driver/C-01/route").json()
    assert route["arriveWithinM"] == 500 and route["loadPosition"] and route["permissions"] == []
    return empty, route


def _load(c, route, position):
    return c.post("/driver/C-01/loading", json={"doorSeconds": 600, "stopsLoaded": 2, "position": position})


def test_loading_is_refused_away_from_the_depot_and_accepted_there(day):
    c, route = day
    with _at("06:00"):
        far = _load(c, route, FAR)
        assert far.status_code == 409 and far.json()["code"] == "not-there"
        assert "km from" in far.json()["detail"] and "ask the office" in far.json()["detail"]
        assert _load(c, route, _here(route["loadPosition"])).status_code == 204


def test_without_any_position_the_driver_must_ask(day):
    c, route = day
    with _at("06:00"):
        r = c.post("/driver/C-01/loading", json={"doorSeconds": 600, "stopsLoaded": 2})
        assert r.status_code == 409 and "location is not known" in r.json()["detail"]


def test_the_phones_last_position_counts_when_the_record_has_none(day):
    c, route = day
    with _at("06:00"):
        assert c.post("/driver/C-01/position", json={"lat": route["loadPosition"][0], "lng": route["loadPosition"][1], "accuracyM": 20}).status_code == 204
        assert c.post("/driver/C-01/loading", json={"doorSeconds": 600, "stopsLoaded": 2}).status_code == 204


def test_a_delivery_is_refused_away_from_the_shop_and_accepted_at_it(day):
    c, route = day
    first = route["stops"][0]
    with _at("06:00"):
        assert _load(c, route, _here(route["loadPosition"])).status_code == 204
    with _at("07:00"):
        r = c.post("/driver/C-01/deliveries", json={**_record(first, "C-01"), "position": FAR})
        assert r.status_code == 409 and r.json()["code"] == "not-there" and first["shop"] in r.json()["detail"]
        near = (first["position"][0] + 0.003, first["position"][1])  # about 330 m away: a shop's place on the map is not exact
        assert c.post("/driver/C-01/deliveries", json={**_record(first, "C-01"), "position": _here(near)}).status_code == 204


def test_poor_gps_accuracy_is_allowed_for_but_only_up_to_a_limit(day):
    c, route = day
    depot = route["loadPosition"]
    off = (depot[0] + 0.006, depot[1])  # about 670 m away
    with _at("06:00"):
        assert _load(c, route, _here(off, accuracy=5000)).status_code == 409  # a 5 km guess proves nothing
        assert _load(c, route, _here(off, accuracy=200)).status_code == 204


def test_the_office_allows_a_request_once_for_that_stop(day):
    c, route = day
    first, second = route["stops"][0], route["stops"][1]
    with _at("06:00"):
        assert _load(c, route, _here(route["loadPosition"])).status_code == 204
    with _at("07:00"):
        ask = c.post("/driver/C-01/permissions", json={"stopId": first["stopId"], "reason": "The shop's address on the map is wrong", "position": FAR})
        assert ask.status_code == 201
        p = ask.json()
        assert p["status"] == "waiting" and p["action"] == "deliver" and p["place"] == first["shop"] and p["distanceM"] > 1000
        assert c.post("/driver/C-01/permissions", json={"stopId": first["stopId"], "reason": "again"}).status_code == 409  # one open request per stop
        assert c.get("/driver/C-01/route").json()["permissions"][0]["status"] == "waiting"
        assert c.post("/driver/C-01/deliveries", json={**_record(first, "C-01"), "position": FAR}).status_code == 409  # not until the office says yes

        office = c.get("/permissions").json()
        assert [x["id"] for x in office] == [p["id"]]
        allowed = c.post(f"/permissions/{p['id']}/decide", json={"allow": True})
        assert allowed.status_code == 200 and allowed.json()["status"] == "allowed" and allowed.json()["decidedBy"]
        assert c.post(f"/permissions/{p['id']}/decide", json={"allow": False}).status_code == 409  # decided once

        # Allowed for this stop only, and only once.
        assert c.post("/driver/C-01/deliveries", json={**_record(second, "C-01"), "position": FAR}).status_code == 409
        assert c.post("/driver/C-01/deliveries", json={**_record(first, "C-01"), "position": FAR}).status_code == 204
        assert c.get("/permissions").json()[0]["used"] is True
        events = [e["title"] for e in c.get("/summary").json()["events"]]
        assert any("as allowed" in t for t in events)


def test_a_refused_request_does_not_allow_anything_and_the_driver_may_ask_again(day):
    c, route = day
    with _at("06:00"):
        p = c.post("/driver/C-01/permissions", json={"stopId": "loading", "reason": "GPS is not working"}).json()
        assert p["action"] == "load" and p["distanceM"] is None
        assert c.post(f"/permissions/{p['id']}/decide", json={"allow": False}).json()["status"] == "refused"
        assert _load(c, route, FAR).status_code == 409
        assert c.post("/driver/C-01/permissions", json={"stopId": "loading", "reason": "Now with a photo of the gate on WhatsApp"}).status_code == 201


def test_requests_are_refused_for_finished_or_unknown_stops(day):
    c, route = day
    with _at("06:00"):
        assert c.post("/driver/C-01/permissions", json={"stopId": "nope", "reason": "x x x"}).status_code == 404
        assert _load(c, route, _here(route["loadPosition"])).status_code == 204
        assert c.post("/driver/C-01/permissions", json={"stopId": "loading", "reason": "too late"}).status_code == 409
        assert c.post("/driver/C-01/permissions", json={"stopId": route["stops"][0]["stopId"], "reason": ""}).status_code == 422


def test_requests_last_through_planning_again(day):
    c, route = day
    with _at("06:00"):
        p = c.post("/driver/C-01/permissions", json={"stopId": "loading", "reason": "Gate is closed, loading outside"}).json()
        assert c.post("/plan/rebuild").status_code == 200
        assert [x["id"] for x in c.get("/permissions").json()] == [p["id"]]


def test_the_check_can_be_switched_off(day, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "ARRIVE_WITHIN_M", 0.0)
    c, route = day
    with _at("06:00"):
        assert _load(c, route, FAR).status_code == 204
