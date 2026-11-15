"""Tests run offline (no map, route or weather services) against a fresh database each time."""
import os

os.environ["USE_ONLINE_SERVICES"] = "0"
os.environ["PLAN_SECONDS"] = "2"
os.environ["FIXED_CLOCK"] = "08:42"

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
