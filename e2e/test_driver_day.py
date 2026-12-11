"""A driver's day in a real browser, against the real backend and the built driver site.

The office adds two trucks and two deliveries for one of them, and lets that truck's driver's phone in when it asks (through the
API, as the office screens do). Then, on a phone-sized screen, the driver asks to sign in with the truck number,
loads the truck and delivers both stops with a name and a signature. The phone is refused everything that is not its
own truck. Finally the office sees both deliveries recorded. Run from the repository root after building the driver site (see .github/workflows/ci.yml):

    cd frontend && VITE_APP=driver npx vite build --outDir dist-driver && cd ..
    python -m pytest -q e2e
"""
import datetime as dt
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "e2e-test-password-123"
API = "http://127.0.0.1:8000"  # vite preview sends /api here (frontend/vite.config.ts)
SITE = "http://127.0.0.1:4174"
ITEM = {"product": "Toned milk (packet)", "category": "dairy", "quantity": 40, "unit": "litres", "halfLifeHours": 96, "storageMinC": 2, "storageMaxC": 6}


def _wait_for(url: str, seconds: float = 60) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} did not start")


def _free(port: int) -> None:
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"port {port} is already in use; stop whatever runs there first")


@pytest.fixture(scope="module")
def servers():
    _free(8000), _free(4174)
    db = Path(tempfile.mkdtemp()) / "e2e.db"
    env = {**os.environ, "APP_PASSWORD": PASSWORD, "COLDCHAIN_DB": str(db), "USE_ONLINE_SERVICES": "0", "SESSION_SECRET": "e2e" * 16, "COLDCHAIN_NO_ENV_FILE": "1"}
    backend = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8000"], cwd=ROOT / "backend", env=env, start_new_session=True)
    site = subprocess.Popen(["npx", "vite", "preview", "--port", "4174", "--strictPort", "--host", "127.0.0.1", "--outDir", "dist-driver"],
                            cwd=ROOT / "frontend", env={**os.environ, "VITE_APP": "driver"}, start_new_session=True)
    try:
        _wait_for(f"{API}/health")
        _wait_for(SITE)
        yield
    finally:
        for p in (site, backend):  # the whole group: npx starts vite as a child process of its own
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(10)


@pytest.fixture(scope="module")
def office(servers):
    """The office's side: one truck and two deliveries that can be made at any time of the day the test runs."""
    with httpx.Client(base_url=API, timeout=60) as c:
        assert c.post("/auth/login", json={"password": PASSWORD}).status_code == 204
        assert c.post("/trucks", json={"id": "C-01", "type": "chilled", "capacity": 300, "driver": "Ravi"}).status_code == 201
        assert c.post("/trucks", json={"id": "C-02", "type": "chilled", "capacity": 300, "driver": "Imran", "spare": True}).status_code == 201
        packed = (dt.date.today() - dt.timedelta(days=1)).isoformat()  # yesterday: valid whichever side of the day change the test runs
        for shop, drop in [("Daily Dairy", "7, 1st Main Road, Yeshwanthpur"), ("Milk Point", "2, Dr Rajkumar Road, Rajajinagar")]:
            order = {"shop": shop, "pickup": "Peenya depot", "drop": drop, "items": [ITEM], "deliverFrom": "04:30", "deliverUntil": "03:30", "packedOn": packed}
            r = c.post("/orders", json=order)
            assert r.status_code == 201, r.text
        route = c.get("/driver/C-01/route").json()
        assert len(route["stops"]) == 2, route
        yield c


@pytest.fixture()
def phone():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # The phone shares its location, as drivers are asked to; the test moves it from the depot to each shop.
        context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                      permissions=["geolocation"], geolocation={"latitude": 13.10, "longitude": 77.40, "accuracy": 15})
        page = context.new_page()
        page.on("dialog", lambda d: d.accept())  # "only n of m loaded?" and similar questions: the driver says yes
        yield page
        browser.close()


def _go_to(page: Page, place) -> None:
    """The truck drives to `place` ([lat, lng]): the phone's GPS shows it there."""
    page.context.set_geolocation({"latitude": place[0], "longitude": place[1], "accuracy": 15})


def _sign(page: Page) -> None:
    """The receiver signs with a finger: a short stroke across the signature area."""
    pad = page.get_by_label("Signature area: the receiver signs here with a finger")
    box = pad.bounding_box()
    x, y = box["x"] + 20, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    for step in range(1, 8):
        page.mouse.move(x + step * 25, y + (10 if step % 2 else -10))
    page.mouse.up()


def test_a_driver_loads_the_truck_and_delivers_every_stop(office, phone: Page):
    page = phone
    page.goto(f"{SITE}/driver?truck=C-01")  # the link the office sends: the truck number is filled in
    expect(page.get_by_label("Truck number")).to_have_value("C-01")
    # A wrong code is refused...
    page.get_by_role("button", name="I have a code from the office").click()
    page.get_by_label("Code").fill("wrng-code")
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_text("That truck number and code do not match")).to_be_visible()
    # ...and with no code at all the driver asks the office, which lets the phone in. No typing beyond the truck number.
    page.get_by_role("button", name="No code? Ask the office instead").click()
    page.get_by_role("button", name="Ask the office to let me in").click()
    expect(page.get_by_text("Waiting for the office")).to_be_visible()
    number = page.locator(".signin__number").inner_text()
    asking = office.get("/sign-in-requests").json()
    assert [(a["truckId"], a["number"]) for a in asking] == [("C-01", number)]  # the office sees the same number as the phone
    assert office.post(f"/sign-in-requests/{asking[0]['id']}/decide", json={"allow": True}).status_code == 204
    expect(page.get_by_text("Waiting for the office")).to_have_count(0, timeout=15_000)  # the phone picked up the answer
    expect(page.get_by_text("Truck C-01")).to_be_visible()

    # This phone is for C-01 only: the office's screens and the other truck are refused by the server itself.
    for path in ("/api/plan", "/api/orders", "/api/trucks", "/api/driver/C-02/route"):
        assert page.request.get(SITE + path).status == 403, path
    assert page.request.post(SITE + "/api/trucks", data={"id": "X-1", "type": "chilled", "capacity": 1, "driver": "x"}, headers={"Origin": SITE}).status == 403
    page.goto(f"{SITE}/driver/truck")
    expect(page.get_by_text("This phone is signed in for truck")).to_be_visible()
    expect(page.get_by_label("This phone is for truck")).to_have_count(0)  # no choosing another truck
    page.goto(f"{SITE}/driver")
    expect(page.get_by_text("Load the truck at the depot first")).to_be_visible()

    # Loading opens only at the depot: away from it the driver is told how far it is.
    route = office.get("/driver/C-01/route").json()
    page.get_by_role("link", name="Load the truck").first.click()
    expect(page.get_by_text("from Peenya")).to_be_visible()
    expect(page.get_by_role("button", name="Doors opened: start loading")).to_have_count(0)
    _go_to(page, route["loadPosition"])

    # Loading at the depot: doors open, both stops ticked, doors closed, off we go.
    for shop in ("Daily Dairy", "Milk Point"):  # nothing can be marked as loaded before the doors are open
        expect(page.get_by_role("button", name=f"{shop}: load")).to_be_disabled()
    page.get_by_role("button", name="Doors opened: start loading").click()
    for shop in ("Daily Dairy", "Milk Point"):
        page.get_by_role("button", name=f"{shop}: load").click()
        expect(page.get_by_role("button", name=f"{shop}: load")).to_have_count(0)  # marked once; only "Undo" changes it
    page.get_by_role("button", name="Doors closed: loading finished").click()
    page.get_by_role("button", name="Start my route").click()
    expect(page.get_by_label("Next stop")).to_be_visible()

    delivered = []
    for _ in range(2):
        next_stop = page.get_by_label("Next stop")
        expect(next_stop.get_by_role("link", name="I have arrived")).to_be_visible()
        if delivered:  # wait for the phone to show the stop after the one just delivered
            expect(next_stop).not_to_contain_text(delivered[-1])
        shop = next((s for s in ("Daily Dairy", "Milk Point") if s not in delivered and next_stop.get_by_text(s).count()), None)
        assert shop, "the next stop is neither delivery"
        next_stop.get_by_role("link", name="I have arrived").click()
        stop = next(s for s in route["stops"] if s["shop"] == shop)
        if not delivered:  # the first shop: at its gate on the next road, so the driver asks the office, which allows it
            expect(page.get_by_text(f"from {shop}")).to_be_visible()
            page.get_by_role("button", name="Ask the office to allow it here").click()
            page.get_by_label("Why can it not be done at the place?").fill("The shop's gate is on the next road")
            page.get_by_role("button", name="Send to the office").click()
            expect(page.get_by_text("Waiting for their answer")).to_be_visible()
            asked = office.get("/permissions").json()
            assert [(p["truckId"], p["place"], p["status"]) for p in asked] == [("C-01", shop, "waiting")]
            assert office.post(f"/permissions/{asked[0]['id']}/decide", json={"allow": True}).status_code == 200
            expect(page.get_by_text("The office allowed this here")).to_be_visible(timeout=30_000)
        else:
            _go_to(page, stop["position"])
        page.get_by_role("button", name="Doors opened: start unloading").click()
        page.get_by_role("button", name="All out").click()
        expect(page.get_by_role("button", name="✓ All out")).to_be_disabled()  # pressing again does not undo it
        page.get_by_role("button", name="Doors closed: unloading finished").click()
        page.get_by_role("button", name="Confirm the delivery").click()
        # Going back keeps the doors-open time and the counts: the stop is not started again.
        page.go_back()
        expect(page.get_by_role("button", name="Confirm the delivery")).to_be_visible()
        expect(page.get_by_role("button", name="Doors opened: start unloading")).to_have_count(0)
        page.get_by_role("button", name="Confirm the delivery").click()
        page.get_by_label("Received by").fill(f"Manager at {shop}")
        _sign(page)
        page.get_by_role("button", name="Send and continue").click()
        delivered.append(shop)
        expect(page).to_have_url(f"{SITE}/driver")
        # The finished stop cannot be sent again: going back shows it as done.
        page.go_back()
        expect(page.get_by_text("This stop is finished")).to_be_visible()
        page.goto(f"{SITE}/driver")

    expect(page.get_by_text("All deliveries are done.")).to_be_visible()

    # The office sees what the driver sent.
    stops = office.get("/driver/C-01/route").json()["stops"]
    assert [s["status"] for s in stops] == ["done", "done"]
    day = office.get("/history/today").json()
    names = {d["receivedBy"] for d in day["delivered"]}
    assert names == {"Manager at Daily Dairy", "Manager at Milk Point"}


def test_the_link_the_office_sends_signs_the_phone_in_with_one_tap(office, phone: Page):
    """The office's "Send on WhatsApp" link carries the truck and a code that works once: one tap and the driver is in."""
    code = office.post("/trucks/C-01/driver-code").json()["code"]
    phone.goto(f"{SITE}/driver?truck=C-01#code={code}")
    expect(phone.get_by_text("Truck C-01")).to_be_visible()
    expect(phone.get_by_role("button", name="Ask the office to let me in")).to_have_count(0)
    assert "#code" not in phone.url  # taken out of the address at once
    # The code is used up: the same link on another phone does not sign in.
    other = phone.context.browser.new_context().new_page()
    other.goto(f"{SITE}/driver?truck=C-01#code={code}")
    expect(other.get_by_text("already used")).to_be_visible()
