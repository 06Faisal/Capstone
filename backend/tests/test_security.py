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
    assert locked.get("/auth/session").json() == {"signedIn": False, "required": True, "role": None, "truckId": None, "username": None, "name": None, "access": None}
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


# ---------------- Drivers see only their own truck
OFFICE_PASSWORD = "correct horse battery"


def _office(app):
    c = TestClient(app)
    assert c.post("/auth/login", json={"password": OFFICE_PASSWORD}).status_code == 204
    return c


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    """Two trucks with a delivery each, and the office signed in."""
    monkeypatch.setattr(config, "APP_PASSWORD", OFFICE_PASSWORD)
    app = create_app(Store(str(tmp_path / "fleet.db"), url=""))
    office = _office(app)
    for truck in ("KA-01", "KA-02"):
        assert office.post("/trucks", json={**TRUCK, "id": truck, "capacity": 15}).status_code == 201
    for shop in ("A", "B"):
        assert office.post("/orders", json={**ORDER, "shop": shop}).status_code == 201  # 10 crates each: one per truck
    assert {r["truckId"] for r in office.get("/plan").json()["routes"]} == {"KA-01", "KA-02"}
    return app, office


def _driver(app, truck, code):
    phone = TestClient(app)
    r = phone.post("/auth/driver-login", json={"truckId": truck, "code": code})
    return phone, r.status_code


def test_a_driver_sees_and_changes_only_their_own_truck(fleet):
    app, office = fleet
    made = office.post("/trucks/KA-01/driver-code").json()
    assert made["truckId"] == "KA-01" and len(made["code"]) == 9
    phone, status = _driver(app, "ka-01", made["code"].lower().replace("-", " "))  # as typed on a phone
    assert status == 204
    assert phone.get("/auth/session").json() == {"signedIn": True, "required": True, "role": "driver", "truckId": "KA-01",
                                                  "username": None, "name": None, "access": None}

    route = phone.get("/driver/KA-01/route")
    assert route.status_code == 200 and route.json()["truckId"] == "KA-01"
    assert phone.get("/meta").status_code == 200
    assert phone.post("/driver/KA-01/loading", json={"doorSeconds": 600, "stopsLoaded": 1}).status_code == 204
    assert phone.post("/driver/KA-01/problems", json={"kind": "traffic"}).status_code == 201

    # Another truck, and every office screen, are closed to this phone; it cannot change anything there either.
    for path in ("/driver/KA-02/route", "/driver/KA-02/doors", "/orders", "/plan", "/trucks", "/problems", "/summary", "/history",
                 "/history/today", "/products", "/signatures/KA-02/x"):
        r = phone.get(path)
        assert r.status_code == 403 and "KA-01" in r.json()["detail"], path
    for path, body in (("/driver/KA-02/loading", {"doorSeconds": 1, "stopsLoaded": 1}), ("/driver/KA-02/problems", {"kind": "traffic"}),
                       ("/orders", ORDER), ("/trucks", {**TRUCK, "id": "X-1"}), ("/plan/rebuild", None), ("/trucks/KA-01/driver-code", None),
                       ("/plan/move", {"fromTruck": "KA-02", "stopId": "x", "toTruck": "KA-01", "toPosition": 1})):
        assert phone.post(path, json=body).status_code == 403, path
    assert phone.delete("/trucks/KA-02").status_code == 403
    assert phone.put("/trucks/KA-01", json=TRUCK).status_code == 403
    assert len(office.get("/trucks").json()) == 2  # nothing changed


def test_wrong_or_missing_codes_do_not_sign_in(fleet):
    app, office = fleet
    code = office.post("/trucks/KA-01/driver-code").json()["code"]
    assert _driver(app, "KA-01", "AAAA-AAAA")[1] == 401
    assert _driver(app, "KA-02", code)[1] == 401  # another truck's code
    assert _driver(app, "NOPE", code)[1] == 401
    assert _driver(app, "KA-02", "")[1] == 422
    assert office.get("/trucks").json()[0].get("code") is None and "hash" not in str(office.get("/trucks").json())
    trucks = office.get("/trucks").json()  # the code is waiting to be used; no phone is signed in yet
    assert [t["driverSignIn"] for t in trucks] == [False, False] and bool(trucks[0]["codeWaitingUntil"]) and trucks[1]["codeWaitingUntil"] is None


def test_a_new_code_signs_the_old_phone_out(fleet):
    app, office = fleet
    old = office.post("/trucks/KA-01/driver-code").json()["code"]
    lost_phone, _ = _driver(app, "KA-01", old)
    assert lost_phone.get("/driver/KA-01/route").status_code == 200
    new = office.post("/trucks/KA-01/driver-code").json()["code"]
    assert new != old
    assert lost_phone.get("/driver/KA-01/route").status_code == 401
    assert lost_phone.get("/auth/session").json()["signedIn"] is False
    assert _driver(app, "KA-01", old)[1] == 401 and _driver(app, "KA-01", new)[1] == 204
    assert office.delete("/trucks/KA-01/driver-code").status_code == 204
    assert _driver(app, "KA-01", new)[1] == 401
    assert office.delete("/trucks/KA-01/driver-code").status_code == 404


def test_removing_a_truck_removes_its_driver_sign_in(fleet):
    app, office = fleet
    code = office.post("/trucks/KA-02/driver-code").json()["code"]
    phone, _ = _driver(app, "KA-02", code)
    office.delete("/orders/" + next(o["id"] for o in office.get("/orders").json() if o["shop"] == "B"))
    assert office.delete("/trucks/KA-02").status_code == 204
    assert phone.get("/driver/KA-02/route").status_code == 401
    assert office.post("/trucks", json={**TRUCK, "id": "KA-02"}).status_code == 201  # a new truck of the same name
    assert phone.get("/driver/KA-02/route").status_code == 401 and _driver(app, "KA-02", code)[1] == 401


def test_a_driver_cookie_cannot_be_turned_into_another(fleet, monkeypatch):
    from app import auth
    app, office = fleet
    office.post("/trucks/KA-01/driver-code")
    version = app.state.service.store.get("driver_access", "KA-01", auth.DriverAccess).version
    forged = TestClient(app)
    body = auth.new_token(auth.Who("driver", "KA-01", version)).split(".")[0]
    for claims in ('{"r":"office"', '{"r":"driver","t":"KA-02"'):  # a cookie edited to say office, or another truck
        tampered = auth.base64.urlsafe_b64encode(claims.encode()).decode() + body[10:]
        forged.cookies.set(auth.COOKIE, f"{tampered}.{auth.new_token().split('.')[1]}")
        assert forged.get("/plan").status_code == 401
    forged.cookies.set(auth.COOKIE, auth.new_token(auth.Who("driver", "KA-01", "an-old-version")))
    assert forged.get("/driver/KA-01/route").status_code == 401


def test_code_guessing_is_cut_off(fleet):
    app, office = fleet
    code = office.post("/trucks/KA-01/driver-code").json()["code"]
    tries, _ = config.RATE_LIMITS["login"]
    phone = TestClient(app, client=("10.9.9.9", 1))
    for _ in range(tries):
        assert phone.post("/auth/driver-login", json={"truckId": "KA-01", "code": "WRNG-CODE"}).status_code == 401
    assert phone.post("/auth/driver-login", json={"truckId": "KA-01", "code": code}).status_code == 429


def test_a_repeated_change_is_kept_per_phone(fleet):
    app, office = fleet
    one, _ = _driver(app, "KA-01", office.post("/trucks/KA-01/driver-code").json()["code"])
    two, _ = _driver(app, "KA-02", office.post("/trucks/KA-02/driver-code").json()["code"])
    key = {"Idempotency-Key": "a1b2c3d4-0000-4000-8000-00000000beef"}
    first = one.post("/driver/KA-01/problems", json={"kind": "traffic"}, headers=key).json()
    second = two.post("/driver/KA-02/problems", json={"kind": "traffic"}, headers=key).json()  # the same key from another phone
    assert first["truckId"] == "KA-01" and second["truckId"] == "KA-02"


def test_forged_and_expired_cookies_are_refused(locked, monkeypatch):
    from app import auth
    for forged in ("", "abc", "9999999999.aaaa.bbbb", auth.new_token()[:-8] + "00000000"):
        locked.cookies.set(auth.COOKIE, forged)
        assert locked.get("/trucks").status_code == 401
    monkeypatch.setattr(config, "OFFICE_SESSION_HOURS", -1)  # an office sign-in that has run out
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
