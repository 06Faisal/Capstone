"""Office accounts: each person signs in with their own username and password, can only do what their access allows,
and every change is in the activity log under their name."""
import pytest
from fastapi.testclient import TestClient

from app import auth, config, live
from app.main import create_app
from app.store import Store

OWNER_PASSWORD = "correct horse battery"
TRUCK = {"id": "KA-01", "type": "chilled", "capacity": 100, "driver": "Ravi"}
ITEM = {"product": "Milk", "category": "dairy", "quantity": 10, "unit": "crates", "halfLifeHours": 72, "storageMinC": 2, "storageMaxC": 4}
ORDER = {"shop": "A", "pickup": "Peenya depot", "drop": "Jayanagar", "items": [ITEM], "deliverFrom": "08:00", "deliverUntil": "12:00", "packedOn": live.today().isoformat()}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "APP_PASSWORD", OWNER_PASSWORD)
    monkeypatch.setitem(config.RATE_LIMITS, "login", (50, 15 * 60))  # these tests sign in many times from one address
    return create_app(Store(str(tmp_path / "accounts.db"), url=""))


def _sign_in(app, username, password):
    c = TestClient(app)
    r = c.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 204, r.text
    return c


@pytest.fixture
def owner(app):
    return _sign_in(app, "owner", OWNER_PASSWORD)


def _add(owner, username, access, password="a-long-first-password"):
    r = owner.post("/users", json={"username": username, "name": username.title(), "access": access, "password": password})
    assert r.status_code == 201, r.text
    return r.json()


def test_the_owner_signs_in_with_or_without_the_username(app):
    assert TestClient(app).post("/auth/login", json={"password": OWNER_PASSWORD}).status_code == 204  # as before accounts existed
    c = _sign_in(app, "Owner", OWNER_PASSWORD)
    assert c.get("/auth/session").json() == {"signedIn": True, "required": True, "role": "office", "truckId": None,
                                             "username": "owner", "name": "Owner", "access": "admin"}


def test_each_person_has_their_own_account(app, owner):
    user = _add(owner, "priya", "dispatcher")
    assert user["access"] == "dispatcher" and "hash" not in user and "salt" not in user
    assert [u["username"] for u in owner.get("/users").json()] == ["owner", "priya"]
    assert TestClient(app).post("/auth/login", json={"username": "priya", "password": "wrong-password-here"}).status_code == 401
    priya = _sign_in(app, "PRIYA ", "a-long-first-password")  # any case, spaces trimmed
    assert priya.get("/auth/session").json()["username"] == "priya"
    assert next(u for u in owner.get("/users").json() if u["username"] == "priya")["lastSignIn"]


def test_accounts_are_checked(owner):
    for bad in ({"username": "ab"}, {"username": "has space"}, {"username": "owner"}, {"password": "short"}, {"access": "god"}):
        body = {"username": "sam", "name": "Sam", "access": "viewer", "password": "a-long-first-password", **bad}
        assert owner.post("/users", json=body).status_code in (409, 422), bad
    _add(owner, "sam", "viewer")
    assert owner.post("/users", json={"username": "Sam", "name": "Sam", "access": "viewer", "password": "a-long-first-password"}).status_code == 409
    assert owner.put("/users/owner", json={"name": "X", "access": "viewer"}).status_code == 409


def test_a_viewer_may_only_look(app, owner):
    _add(owner, "vera", "viewer")
    vera = _sign_in(app, "vera", "a-long-first-password")
    assert vera.get("/orders").status_code == 200 and vera.get("/plan").status_code == 200
    r = vera.post("/trucks", json=TRUCK)
    assert r.status_code == 403 and "only view" in r.json()["detail"]
    assert vera.post("/plan/rebuild").status_code == 403
    assert vera.get("/users").status_code == 403 and vera.get("/audit").status_code == 403


def test_a_dispatcher_does_the_day_but_not_accounts(app, owner):
    _add(owner, "dev", "dispatcher")
    dev = _sign_in(app, "dev", "a-long-first-password")
    assert dev.post("/trucks", json=TRUCK).status_code == 201
    assert dev.post("/orders", json=ORDER).status_code == 201
    assert dev.get("/users").status_code == 403
    assert dev.post("/users", json={"username": "evil", "name": "E", "access": "admin", "password": "a-long-first-password"}).status_code == 403
    assert dev.get("/audit").status_code == 403


def test_access_changes_count_at_once_and_switching_off_signs_out(app, owner):
    _add(owner, "kim", "dispatcher")
    kim = _sign_in(app, "kim", "a-long-first-password")
    assert owner.put("/users/kim", json={"name": "Kim", "access": "viewer"}).status_code == 200
    assert kim.post("/trucks", json=TRUCK).status_code == 403  # the same sign-in, now only looking
    assert owner.put("/users/kim", json={"name": "Kim", "access": "viewer", "disabled": True}).status_code == 200
    assert kim.get("/orders").status_code == 401
    assert TestClient(app).post("/auth/login", json={"username": "kim", "password": "a-long-first-password"}).status_code == 401
    assert owner.delete("/users/kim").status_code == 204 and owner.delete("/users/kim").status_code == 404


def test_an_admin_cannot_lock_themselves_out(app, owner):
    _add(owner, "ada", "admin")
    ada = _sign_in(app, "ada", "a-long-first-password")
    assert ada.put("/users/ada", json={"name": "Ada", "access": "viewer"}).status_code == 409
    assert ada.put("/users/ada", json={"name": "Ada", "access": "admin", "disabled": True}).status_code == 409
    assert ada.delete("/users/ada").status_code == 409


def test_changing_a_password_signs_other_devices_out(app, owner):
    _add(owner, "lee", "dispatcher")
    laptop, phone = _sign_in(app, "lee", "a-long-first-password"), _sign_in(app, "lee", "a-long-first-password")
    assert laptop.post("/auth/password", json={"current": "wrong", "new": "my-own-new-password"}).status_code == 409
    assert laptop.post("/auth/password", json={"current": "a-long-first-password", "new": "short"}).status_code == 422
    assert laptop.post("/auth/password", json={"current": "a-long-first-password", "new": "my-own-new-password"}).status_code == 204
    assert laptop.get("/orders").status_code == 200  # this device got a new sign-in
    assert phone.get("/orders").status_code == 401
    _sign_in(app, "lee", "my-own-new-password")
    assert owner.post("/auth/password", json={"current": OWNER_PASSWORD, "new": "another-long-password"}).status_code == 409  # set in the server settings


def test_an_admin_sets_a_new_password_for_someone_who_forgot(app, owner):
    _add(owner, "joe", "viewer")
    joe = _sign_in(app, "joe", "a-long-first-password")
    assert owner.post("/users/joe/password", json={"password": "a-brand-new-password"}).status_code == 204
    assert joe.get("/orders").status_code == 401
    _sign_in(app, "joe", "a-brand-new-password")


def test_sign_out_everywhere(app, owner):
    other = _sign_in(app, "owner", OWNER_PASSWORD)
    assert owner.post("/auth/logout-everywhere").status_code == 204
    assert owner.get("/orders").status_code == 401 and other.get("/orders").status_code == 401
    _sign_in(app, "owner", OWNER_PASSWORD).get("/orders").raise_for_status()  # signing in again works


def test_every_change_is_logged_with_who_made_it(app, owner):
    _add(owner, "priya", "dispatcher")
    priya = _sign_in(app, "priya", "a-long-first-password")
    priya.post("/trucks", json=TRUCK)
    order = priya.post("/orders", json=ORDER).json()
    priya.delete(f"/orders/{order['id']}")
    TestClient(app).post("/auth/login", json={"username": "priya", "password": "a-wrong-guess"})
    log = owner.get("/audit").json()
    assert [(e["actor"], e["action"]) for e in log[:5]] == [("priya", "Refused sign-in"), ("priya", "Removed an order"), ("priya", "Added an order"),
                                                             ("priya", "Added a truck"), ("priya", "Signed in")]
    assert log[3]["actorName"] == "Priya" and "KA-01" in log[3]["detail"]
    assert any(e["action"] == "Added an account" and "priya" in e["detail"] for e in log)
    assert all("a-long-first-password" not in e["detail"] for e in log)  # passwords are never written down


def test_refused_changes_are_not_logged(app, owner):
    before = len(owner.get("/audit").json())
    assert owner.post("/trucks", json={**TRUCK, "capacity": 0}).status_code == 422
    assert owner.delete("/orders/nope").status_code == 404
    assert len(owner.get("/audit").json()) == before


def test_cookies_from_before_accounts_still_belong_to_the_owner(app):
    import base64
    import json
    import time
    body = base64.urlsafe_b64encode(json.dumps({"exp": int(time.time()) + 600, "n": "x", "r": "office"}).encode()).decode().rstrip("=")
    old = TestClient(app)
    old.cookies.set(auth.COOKIE, f"{body}.{auth._sign(body)}")  # as signed by the version before accounts
    assert old.get("/auth/session").json()["username"] == "owner"


def test_a_late_reading_never_removes_newer_ones(client, monkeypatch):
    """A reading kept on a phone without signal arrives after newer ones: it goes in its place, and the newer ones stay."""
    limit = client.get("/driver/C-01/route").json()["maxTemp"]
    monkeypatch.setattr(config, "FIXED_CLOCK", "08:40")
    client.post("/driver/C-01/temperature", json={"tempC": limit - 1})
    monkeypatch.setattr(config, "FIXED_CLOCK", "08:42")
    client.post("/driver/C-01/temperature", json={"tempC": limit - 0.5, "at": "08:30"})  # taken at 08:30, sent now
    times = [r["time"] for r in client.get("/driver/C-01/route").json()["readings"]]
    assert times == ["08:40", "08:30"]  # newest first, both kept


def test_request_limits_count_per_account_not_per_address(app, owner, monkeypatch):
    """A whole office shares one internet address: one busy person must not use up everyone's requests."""
    _add(owner, "ann", "dispatcher")
    _add(owner, "ben", "dispatcher")
    ann, ben = _sign_in(app, "ann", "a-long-first-password"), _sign_in(app, "ben", "a-long-first-password")
    monkeypatch.setitem(config.RATE_LIMITS, "read", (3, 60))
    assert [ann.get("/trucks").status_code for _ in range(4)] == [200, 200, 200, 429]
    assert ben.get("/trucks").status_code == 200  # same address, own limit


def test_signing_out_ends_the_sign_in_on_the_server(app, owner):
    """A copy of the cookie (left on a shared computer, or stolen) stops working once its owner signs out."""
    copy = TestClient(app)
    copy.cookies.set(auth.COOKIE, owner.cookies.get(auth.COOKIE))
    assert copy.get("/orders").status_code == 200
    assert owner.post("/auth/logout").status_code == 204
    assert copy.get("/orders").status_code == 401
    _sign_in(app, "owner", OWNER_PASSWORD).get("/orders").raise_for_status()  # signing in again works


def test_office_sign_ins_last_a_working_day_and_drivers_a_week(app):
    import time
    office = auth.read_token(auth.new_token(auth.Who("office", user="owner")))
    driver = auth.read_token(auth.new_token(auth.Who("driver", "KA-01", "v")))
    assert office.expires - time.time() <= config.OFFICE_SESSION_HOURS * 3600 + 5
    assert driver.expires - time.time() > 6 * 24 * 3600


def test_admins_are_warned_about_many_refused_sign_ins(app, owner, monkeypatch):
    monkeypatch.setattr(config, "REFUSED_SIGN_IN_ALERT", 3)
    assert owner.get("/audit/sign-ins").json()["alert"] is False
    for _ in range(3):
        TestClient(app).post("/auth/login", json={"username": "nobody", "password": "a-wrong-guess"})
    seen = owner.get("/audit/sign-ins").json()
    assert seen["refused"] == 3 and seen["alert"] and seen["latest"]
    _add(owner, "dee", "dispatcher")
    assert _sign_in(app, "dee", "a-long-first-password").get("/audit/sign-ins").status_code == 403
