"""The office side in a real browser, against the real backend and the built office site.

The owner signs in and gives a dispatcher and a viewer their own accounts. The dispatcher signs in, adds a truck, an
order for today and one for a later day, sees today's plan and the draft plan for the later day. The viewer can look but
not change anything, and has no Users screen. Run from the repository root after building the office site:

    cd frontend && VITE_APP=office npx vite build && cd ..
    python -m pytest -q e2e/test_office_day.py
"""
import datetime as dt
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from test_driver_day import _free, _wait_for

ROOT = Path(__file__).resolve().parent.parent
OWNER_PASSWORD = "e2e-owner-password-123"
API = "http://127.0.0.1:8000"  # vite preview sends /api here (frontend/vite.config.ts)
SITE = "http://127.0.0.1:4175"


@pytest.fixture(scope="module")
def servers():
    _free(8000), _free(4175)
    db = Path(tempfile.mkdtemp()) / "office.db"
    env = {**os.environ, "APP_PASSWORD": OWNER_PASSWORD, "COLDCHAIN_DB": str(db), "USE_ONLINE_SERVICES": "0", "SESSION_SECRET": "e2e" * 16, "PLAN_SECONDS": "2", "COLDCHAIN_NO_ENV_FILE": "1"}
    backend = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8000"], cwd=ROOT / "backend", env=env, start_new_session=True)
    site = subprocess.Popen(["npx", "vite", "preview", "--port", "4175", "--strictPort", "--host", "127.0.0.1"],
                            cwd=ROOT / "frontend", env={**os.environ, "VITE_APP": "office"}, start_new_session=True)
    try:
        _wait_for(f"{API}/health")
        _wait_for(SITE)
        yield
    finally:
        for p in (site, backend):
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(10)


@pytest.fixture()
def page(servers):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.on("dialog", lambda d: d.accept())
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        yield page
        browser.close()
        assert errors == [], errors  # no screen failed to draw


def _sign_in(page: Page, username: str, password: str) -> None:
    page.goto(SITE + "/")
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("link", name="Overview", exact=True)).to_be_visible()


def _menu(page: Page):
    return page.get_by_role("navigation", name="Main")


def _go(page: Page, screen: str) -> None:
    """By the link's address: its text gains a count (\"Trucks 1\") once the menu's counts have loaded."""
    _menu(page).locator(f'a[href="/{screen.lower()}"]').click()


def _add_account(page: Page, name: str, username: str, access: str, password: str) -> None:
    page.get_by_label("Name", exact=True).fill(name)
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Access", exact=True).select_option(access)
    page.get_by_label("First password").fill(password)
    page.get_by_role("button", name="Add account").click()
    expect(page.get_by_text(f"Account {username} added")).to_be_visible()


def test_an_office_day_with_accounts_and_orders_for_later(page: Page):
    _sign_in(page, "owner", OWNER_PASSWORD)
    _go(page, "Users")
    _add_account(page, "Priya Kumar", "priya", "dispatcher", "priya-first-password")
    _add_account(page, "Vera Rao", "vera", "viewer", "vera-first-password")
    page.get_by_role("button", name="Sign out", exact=True).click()

    # The dispatcher's day: a truck, an order for today and one for the day after tomorrow.
    _sign_in(page, "priya", "priya-first-password")
    expect(_menu(page).get_by_role("link", name="Users")).to_have_count(0)
    _go(page, "Trucks")
    page.get_by_label("Truck name or number").fill("C-01")
    page.get_by_label("How many crates it holds").fill("300")
    page.get_by_label("Driver's name").fill("Ravi")
    page.get_by_role("button", name="Add truck").click()
    expect(page.locator("td", has_text="C-01")).to_be_visible()

    later = dt.date.today() + dt.timedelta(days=2)
    _go(page, "Orders")
    for shop, drop, day in [("Daily Dairy", "Yeshwanthpur", None), ("Milk Point", "Rajajinagar", later)]:
        page.get_by_label("Deliver to").fill(shop)
        page.get_by_label("Drop location").fill(drop)
        page.get_by_label("Product name").fill("Toned milk (packet)")
        page.get_by_label("Quantity").fill("30")
        if day:
            page.get_by_label("Deliver on").fill(day.isoformat())
        page.get_by_label("Deliver from").fill("04:30")
        page.get_by_label("Deliver until").fill("03:30")
        page.get_by_role("button", name="Add order").click()
        expect(page.get_by_text(f"Order for {shop} added")).to_be_visible()
    expect(page.get_by_role("button", name="Today (1)")).to_be_visible()
    expect(page.get_by_role("button", name="Later days (1)")).to_be_visible()

    _go(page, "Plan")
    expect(page.get_by_text("Daily Dairy").first).to_be_visible()  # today's plan has today's order only
    expect(page.get_by_text("Milk Point")).to_have_count(0)
    page.locator(".tabs button").nth(1).click()  # the later day
    expect(page.get_by_role("heading", name="Draft plan for")).to_be_visible(timeout=60_000)
    expect(page.get_by_text("Milk Point")).to_be_visible()
    page.get_by_role("button", name="Sign out", exact=True).click()

    # The viewer may look, not change.
    _sign_in(page, "vera", "vera-first-password")
    expect(page.get_by_text("Your account can look at everything but change nothing.")).to_be_visible()
    _go(page, "Trucks")
    page.get_by_role("switch").first.click()
    expect(page.get_by_text("Your account can only view.")).to_be_visible()

    # The activity log names who did what.
    page.get_by_role("button", name="Sign out", exact=True).click()
    _sign_in(page, "owner", OWNER_PASSWORD)
    _go(page, "Users")
    log = page.locator("section", has_text="Activity log")
    expect(log.get_by_text("Added a truck")).to_be_visible()
    expect(log.get_by_text("Priya Kumar").first).to_be_visible()

    # History and the account page draw, with the search, the date and the alerts switch.
    _go(page, "History")
    expect(page.get_by_role("heading", name="History")).to_be_visible()
    expect(page.get_by_label("Show days up to this date")).to_be_visible()
    page.get_by_role("link", name="Owner").click()
    expect(page.get_by_role("button", name="Turn alerts on")).to_be_visible()
