"""Drivers sign in with a code that works once, for five minutes, or by asking the office to let their phone in."""
import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import create_app
from app.store import Store
from tests.test_security import OFFICE_PASSWORD, TRUCK, _driver, _office


@pytest.fixture
def office(tmp_path, monkeypatch):
    """One truck, the office signed in, passwords required (as on the server)."""
    monkeypatch.setattr(config, "APP_PASSWORD", OFFICE_PASSWORD)
    app = create_app(Store(str(tmp_path / "signin.db"), url=""))
    office = _office(app)
    assert office.post("/trucks", json=TRUCK).status_code == 201
    return app, office


def test_a_code_works_once(office):
    app, office = office
    code = office.post("/trucks/KA-01/driver-code").json()
    assert code["runsOutAt"]
    assert next(t for t in office.get("/trucks").json() if t["id"] == "KA-01")["codeWaitingUntil"] == code["runsOutAt"]
    first, status = _driver(app, "KA-01", code["code"])
    assert status == 204 and first.get("/driver/KA-01/route").status_code in (200, 404)
    second = TestClient(app)
    r = second.post("/auth/driver-login", json={"truckId": "KA-01", "code": code["code"]})
    assert r.status_code == 401 and "already used" in r.json()["detail"]
    # The phone it signed in stays signed in, and the office no longer sees a code waiting.
    assert first.get("/auth/session").json()["signedIn"] is True
    assert next(t for t in office.get("/trucks").json() if t["id"] == "KA-01")["codeWaitingUntil"] is None


def test_an_unused_code_runs_out(office, monkeypatch):
    app, office = office
    monkeypatch.setattr(config, "DRIVER_CODE_MINUTES", 0.0)
    code = office.post("/trucks/KA-01/driver-code").json()
    _, status = _driver(app, "KA-01", code["code"])
    assert status == 401


def _ask(app, truck="ka-01"):
    phone = TestClient(app, headers={"user-agent": "Mozilla/5.0 (Linux; Android 14)"})
    r = phone.post("/auth/driver-request", json={"truckId": truck})
    return phone, r


def test_the_office_lets_a_phone_in(office):
    app, office = office
    phone, r = _ask(app)
    assert r.status_code == 201
    ticket = r.json()
    assert ticket["truckId"] == "KA-01" and len(ticket["number"]) == 4 and ticket["secondsLeft"] == 300
    wait = lambda p, secret=ticket["secret"]: p.post(f"/auth/driver-request/{ticket['id']}/wait", json={"secret": secret})  # noqa: E731
    assert wait(phone).json()["status"] == "waiting"
    assert phone.get("/driver/KA-01/route").status_code == 401  # not in yet

    asking = office.get("/sign-in-requests").json()
    assert [(a["truckId"], a["number"], a["device"]) for a in asking] == [("KA-01", ticket["number"], "Android phone")]
    assert office.post(f"/sign-in-requests/{ticket['id']}/decide", json={"allow": True}).status_code == 204
    assert office.get("/sign-in-requests").json() == []

    # Another phone cannot collect it without the secret; the asking phone can, once.
    other = TestClient(app)
    assert wait(other, "x" * 20).json()["status"] == "expired"
    assert wait(phone).json()["status"] == "allowed"
    assert phone.get("/auth/session").json()["truckId"] == "KA-01"
    assert phone.get("/driver/KA-01/route").status_code != 401
    assert wait(other).json()["status"] == "expired"  # used up
    assert next(t for t in office.get("/trucks").json() if t["id"] == "KA-01")["driverSignIn"] is True


def test_the_office_refuses_a_phone(office):
    app, office = office
    phone, r = _ask(app)
    t = r.json()
    assert office.post(f"/sign-in-requests/{t['id']}/decide", json={"allow": False}).status_code == 204
    answer = phone.post(f"/auth/driver-request/{t['id']}/wait", json={"secret": t["secret"]}).json()
    assert answer["status"] == "refused" and phone.get("/auth/session").json()["signedIn"] is False
    assert office.post(f"/sign-in-requests/{t['id']}/decide", json={"allow": True}).status_code == 409


def test_an_unanswered_request_runs_out(office, monkeypatch):
    app, office = office
    phone, r = _ask(app)
    t = r.json()
    monkeypatch.setattr(config, "DRIVER_CODE_MINUTES", 0.0)
    assert office.get("/sign-in-requests").json() == []
    assert phone.post(f"/auth/driver-request/{t['id']}/wait", json={"secret": t["secret"]}).json()["status"] == "expired"
    assert office.post(f"/sign-in-requests/{t['id']}/decide", json={"allow": True}).status_code == 404


def test_requests_name_a_real_truck_and_are_limited(office):
    app, office = office
    assert _ask(app, "XX-99")[1].status_code == 404
    numbers = [_ask(app)[1].json()["number"] for _ in range(3)]
    assert len(set(numbers)) == 3  # phones asking for one truck at once never show the same number
    assert _ask(app)[1].status_code in (409, 429)
    asking = office.get("/sign-in-requests").json()
    assert all(a["othersAsking"] == 2 for a in asking)  # the office is told more than one phone is asking


def test_drivers_and_viewers_cannot_let_phones_in(office):
    app, office = office
    _, r = _ask(app)
    t = r.json()
    code = office.post("/trucks/KA-01/driver-code").json()["code"]
    phone, _ = _driver(app, "KA-01", code)
    assert phone.get("/sign-in-requests").status_code == 403
    assert phone.post(f"/sign-in-requests/{t['id']}/decide", json={"allow": True}).status_code == 403
