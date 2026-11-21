"""What keeps the app safe: limits on what may be entered, the password, request limits, and surviving bad saved data."""
import hashlib
import hmac

import pytest
from fastapi.testclient import TestClient

from app import config, live
from app.main import create_app
from app.store import Store

ITEM = {"product": "Milk", "category": "dairy", "quantity": 10, "unit": "crates", "halfLifeHours": 72, "storageMinC": 2, "storageMaxC": 4}
ORDER = {"shop": "A", "pickup": "Peenya depot", "drop": "Jayanagar", "items": [ITEM], "deliverFrom": "08:00", "deliverUntil": "12:00", "packedOn": live.today().isoformat()}
TRUCK = {"id": "KA-01", "type": "chilled", "capacity": 100, "driver": "Ravi"}
SCREENS = ("/plan", "/summary", "/problems", "/trucks", "/orders")


@pytest.mark.parametrize("change", [
    {"capacity": 1e18}, {"capacity": 0}, {"capacity": -5}, {"capacity": "Infinity"}, {"capacity": config.MAX_TRUCK_CAPACITY + 1},
    {"id": ""}, {"id": "a/b"}, {"id": "<img src=x onerror=alert(1)>"}, {"id": "x" * 30}, {"driver": "x" * 200}, {"type": "warm"},
])
def test_bad_trucks_are_refused(empty, change):
    r = empty.post("/trucks", json={**TRUCK, **change})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert empty.get("/trucks").json() == []


@pytest.mark.parametrize("order,item", [
    ({"deliverFrom": "25:00", "deliverUntil": "99:99"}, {}), ({"deliverFrom": "12:00", "deliverUntil": "08:00"}, {}),
    ({"packedOn": "2026-11-15T10:00:00+05:30"}, {}), ({"packedOn": "yesterday"}, {}), ({"drop": "x" * 500}, {}), ({"shop": " "}, {}),
    ({}, {"quantity": 1e18}), ({}, {"quantity": 0}), ({}, {"quantity": "NaN"}), ({}, {"halfLifeHours": 1e-9}), ({}, {"halfLifeHours": 1e300}),
    ({}, {"storageMinC": -1e9, "storageMaxC": -1e9}), ({}, {"storageMinC": 9, "storageMaxC": 2}), ({"items": []}, {}), ({"items": [ITEM] * 40}, {}),
])
def test_bad_orders_are_refused(empty, order, item):
    body = {**ORDER, **order}
    if item:
        body["items"] = [{**ITEM, **item}]
    assert empty.post("/orders", json=body).status_code == 422
    assert empty.get("/orders").json() == []


def test_largest_allowed_values_still_plan(empty):
    assert empty.post("/trucks", json={**TRUCK, "capacity": config.MAX_TRUCK_CAPACITY}).status_code == 201
    assert empty.post("/orders", json={**ORDER, "items": [{**ITEM, "quantity": config.MAX_QUANTITY}]}).status_code == 201
    for path in SCREENS:
        assert empty.get(path).status_code == 200
    assert empty.get("/plan").json()["unplanned"]  # too much for the truck: left out and explained, not a crash


def test_bad_saved_records_do_not_break_the_screens(tmp_path):
    """A truck saved by the old version with an impossible capacity used to make every screen answer 500."""
    store = Store(str(tmp_path / "old.db"), url="")
    store._run("INSERT INTO records (collection, id, body, seq) VALUES ('trucks', 'BIG', ?, 1)",
               ('{"id":"BIG","type":"chilled","capacity":1e18,"driver":"x","spare":false,"role":"Regular route truck","availableToday":true}',))
    with TestClient(create_app(store)) as c:
        assert c.post("/trucks", json=TRUCK).status_code == 201
        assert c.post("/orders", json=ORDER).status_code == 201
        for path in SCREENS:
            assert c.get(path).status_code == 200
        assert [t["id"] for t in c.get("/trucks").json()] == ["KA-01"]
        assert len(c.get("/plan").json()["routes"]) == 1


def test_solver_holds_any_number():
    from app import vrp
    inp = vrp.VrpInput(km=[[0, 1e30], [1e30, 0]], minutes=[[0, float("nan")], [5, 0]], service=[0, 15], windows=[(0, 1440), (1e12, 1e15)], load=[0, 1e30],
                       capacity=[1e300], cost_per_km=40, cost_per_late_minute=20, drop_cost=1e6)
    assert vrp.solve(inp, 0.5) is not None


def test_same_truck_name_in_other_letters_is_one_truck(empty):
    assert empty.post("/trucks", json=TRUCK).status_code == 201
    assert empty.post("/trucks", json={**TRUCK, "id": "ka-01"}).status_code == 409


def test_unexpected_errors_tell_the_caller_nothing(tmp_path, monkeypatch):
    app = create_app(Store(str(tmp_path / "t.db"), url=""))
    monkeypatch.setattr(app.state.service, "orders", lambda: 1 / 0)
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/orders")
        assert r.status_code == 500 and "division" not in r.text and "Traceback" not in r.text


# ---------------- The password
@pytest.fixture
def locked(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "APP_PASSWORD", "correct horse battery")
    with TestClient(create_app(Store(str(tmp_path / "locked.db"), url=""))) as c:
        yield c


def test_nothing_is_readable_or_changeable_without_signing_in(locked):
    assert locked.get("/health").status_code == 200
    assert locked.get("/auth/session").json() == {"signedIn": False, "required": True}
    for path in (*SCREENS, "/products", "/meta", "/driver/KA-01/route", "/openapi.json"):
        assert locked.get(path).status_code in (401, 404), path
    assert locked.post("/trucks", json=TRUCK).status_code == 401
    assert locked.delete("/trucks/KA-01").status_code == 401
    assert locked.post("/plan/rebuild").status_code == 401


def test_sign_in_and_out(locked):
    assert locked.post("/auth/login", json={"password": "wrong"}).status_code == 401
    r = locked.post("/auth/login", json={"password": "correct horse battery"})
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert locked.get("/auth/session").json()["signedIn"] is True
    assert locked.post("/trucks", json=TRUCK).status_code == 201
    assert locked.post("/auth/logout").status_code == 204
    assert locked.get("/trucks").status_code == 401


def test_forged_and_expired_cookies_are_refused(locked, monkeypatch):
    from app import auth
    for forged in ("", "abc", "9999999999.aaaa.bbbb", auth.new_token()[:-8] + "00000000"):
        locked.cookies.set(auth.COOKIE, forged)
        assert locked.get("/trucks").status_code == 401
    monkeypatch.setattr(config, "SESSION_HOURS", -1)
    locked.cookies.set(auth.COOKIE, auth.new_token())
    assert locked.get("/trucks").status_code == 401


def test_password_guessing_is_cut_off(locked):
    tries, _ = config.RATE_LIMITS["login"]
    for _ in range(tries):
        assert locked.post("/auth/login", json={"password": "guess"}).status_code == 401
    r = locked.post("/auth/login", json={"password": "correct horse battery"})  # even the right one waits now
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_requests_from_another_website_are_refused(locked):
    locked.post("/auth/login", json={"password": "correct horse battery"})
    assert locked.post("/trucks", json=TRUCK, headers={"Origin": "https://evil.example"}).status_code == 403
    assert locked.post("/trucks", json=TRUCK, headers={"Origin": "http://testserver"}).status_code == 201


def test_production_without_a_password_refuses_everything(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    with TestClient(create_app(Store(str(tmp_path / "p.db"), url=""))) as c:
        assert c.get("/trucks").status_code == 503
        assert c.get("/docs").status_code in (404, 503)


def test_request_limits(empty, monkeypatch):
    monkeypatch.setitem(config.RATE_LIMITS, "plan", (2, 60))
    assert [empty.post("/plan/rebuild").status_code for _ in range(3)] == [200, 200, 429]
    monkeypatch.setitem(config.RATE_LIMITS, "write", (3, 60))
    codes = [empty.post("/trucks", json={**TRUCK, "id": f"T-{i}"}).status_code for i in range(5)]
    assert codes == [201, 201, 201, 429, 429]


# ---------------- Live traffic from Google (optional)
def _fake_google(calls):
    import httpx

    def post(url, json, headers, **_):
        calls.append(len(json["origins"]) * len(json["destinations"]))
        assert headers["X-Goog-Api-Key"] == "test-key"
        rows = [{"originIndex": i, "destinationIndex": j, "duration": "1200s", "condition": "ROUTE_EXISTS"} for i in range(len(json["origins"])) for j in range(len(json["destinations"]))]
        return httpx.Response(200, json=rows)
    return post


def test_live_traffic_is_used_kept_and_capped(tmp_path, monkeypatch):
    import httpx
    from app import geo
    store = Store(str(tmp_path / "g.db"), url="")
    a, b, c = (13.0, 77.5), (13.1, 77.6), (12.9, 77.7)
    monkeypatch.setattr(config, "USE_ONLINE_SERVICES", True)
    monkeypatch.setattr(geo, "_get", lambda *args, **kw: None)  # the free services stay offline here
    assert geo.refresh_live_traffic([a, b], store) is False  # no key: nothing is asked
    monkeypatch.setattr(config, "GOOGLE_MAPS_SERVER_KEY", "test-key")
    monkeypatch.setattr(config, "GOOGLE_MONTHLY_ELEMENTS", 9)
    calls: list[int] = []
    monkeypatch.setattr(httpx, "post", _fake_google(calls))

    assert geo.refresh_live_traffic([a, b], store) and calls == [4]
    minutes, _ = geo.free_flow([a, b], store)
    assert minutes[0][1] == pytest.approx(20 / geo.traffic_factor(geo.dt.datetime.now(geo.IST).hour * 60 + geo.dt.datetime.now(geo.IST).minute), rel=0.05)
    assert geo.traffic_source(store) == "live"
    assert geo.refresh_live_traffic([a, b], store) and calls == [4]  # already known today: not asked, not charged again
    assert geo.refresh_live_traffic([a, b, c], store) and sum(calls) == 4 + 3 + 2  # only the pairs with the new place
    assert geo.refresh_live_traffic([a, b, c, (12.8, 77.4)], store) and sum(calls) == 9  # allowance used up: nothing more is asked


def test_the_driver_site_may_change_data(locked, monkeypatch):
    locked.post("/auth/login", json={"password": "correct horse battery"})
    driver = {"Origin": "https://coldchain-driver.vercel.app"}
    assert locked.post("/trucks", json=TRUCK, headers=driver).status_code == 403  # not trusted until it is named
    monkeypatch.setattr(config, "DRIVER_APP_URL", "https://coldchain-driver.vercel.app")
    assert locked.post("/trucks", json=TRUCK, headers=driver).status_code == 201


def test_guessing_from_other_addresses_never_locks_the_owner_out(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "APP_PASSWORD", "correct horse battery staple")
    app = create_app(Store(str(tmp_path / "l.db"), url=""))
    for i in range(60):
        TestClient(app, client=(f"10.0.0.{i}", 1)).post("/auth/login", json={"password": "guess"})
    assert TestClient(app, client=("192.168.1.5", 1)).post("/auth/login", json={"password": "correct horse battery staple"}).status_code == 204


def test_the_cookie_key_is_not_a_quick_function_of_the_password(monkeypatch):
    from app import auth
    monkeypatch.setattr(config, "APP_PASSWORD", "pw-one-is-long-enough")
    monkeypatch.setattr(config, "SESSION_SECRET", "")
    slow = auth._key()
    assert slow != hmac.new(b"pw-one-is-long-enough", b"coldchain-session-v1", hashlib.sha256).digest()
    monkeypatch.setattr(config, "SESSION_SECRET", "a" * 64)
    token = auth.new_token()
    assert auth.valid_token(token) and auth._key() != slow
    monkeypatch.setattr(config, "SESSION_SECRET", "b" * 64)
    assert not auth.valid_token(token)  # a new secret signs everyone out


def test_every_answer_carries_a_request_id_and_errors_give_it_as_reference(tmp_path, monkeypatch):
    app = create_app(Store(str(tmp_path / "r.db"), url=""))
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/health")
    assert r.status_code == 200 and r.json()["database"] == "ok" and len(r.headers["X-Request-ID"]) >= 8
    assert c.get("/health", headers={"X-Request-ID": "trace-12345678"}).headers["X-Request-ID"] == "trace-12345678"
    monkeypatch.setattr(app.state.service, "trucks", lambda: 1 / 0)
    broken = c.get("/trucks")
    assert broken.status_code == 500 and broken.headers["X-Request-ID"] in broken.json()["detail"] and "ZeroDivision" not in broken.text


def test_health_says_when_the_database_does_not_answer(tmp_path, monkeypatch):
    app = create_app(Store(str(tmp_path / "h.db"), url=""))
    monkeypatch.setattr(app.state.service.store, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    r = TestClient(app, raise_server_exceptions=False).get("/health")
    assert r.status_code == 503 and r.json()["database"] == "not answering"
