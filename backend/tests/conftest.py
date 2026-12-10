"""Tests run offline (no map, route or weather services) against a fresh database each time.

With TEST_DATABASE_URL set (a Postgres database just for tests: it is emptied before every test), every test runs on
Postgres instead of a SQLite file, as the server does in production. CI does both."""
import os

os.environ["COLDCHAIN_NO_ENV_FILE"] = "1"  # never your backend/.env: no real keys, never the live database
os.environ["USE_ONLINE_SERVICES"] = "0"
os.environ["PLAN_SECONDS"] = "2"
os.environ["FIXED_CLOCK"] = "08:42"
# Most tests are about other rules and send records without a phone position, so the "at the place" check is off for
# them; tests/test_at_the_place.py switches it on (fixture `at_the_place`).
os.environ["ARRIVE_WITHIN_M"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402
from app.store import Store  # noqa: E402
from tests.sample_day import seed  # noqa: E402


@pytest.fixture
def client(tmp_path):
    """A server holding the sample morning."""
    app = create_app(Store(str(tmp_path / "test.db"), url=""))
    seed(app.state.service)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def empty(tmp_path):
    """A server with no data, as a new user starts."""
    with TestClient(create_app(Store(str(tmp_path / "empty.db"), url=""))) as c:
        yield c


@pytest.fixture(autouse=True)
def _on_postgres(monkeypatch):
    """Points every Store at TEST_DATABASE_URL, emptied first, when that is set."""
    test_db = os.getenv("TEST_DATABASE_URL")
    if not test_db:
        yield
        return
    import psycopg
    with psycopg.connect(test_db, autocommit=True) as conn:
        for table in ("records", "cache", "rate_limits", "budgets", "schema_version"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
    plain, opened = Store.__init__, []

    def on_postgres(self, path=None, url=None):
        plain(self, path, test_db)
        opened.append(self)
    monkeypatch.setattr(Store, "__init__", on_postgres)
    yield
    for store in opened:  # Postgres allows about 100 connections: each test gives its own back
        store.close()


@pytest.fixture
def at_the_place(monkeypatch):
    """Loading, collecting and delivering need the phone at the place, as on the real server."""
    from app import config
    monkeypatch.setattr(config, "ARRIVE_WITHIN_M", 500.0)
