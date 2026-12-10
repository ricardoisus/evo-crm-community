from __future__ import annotations

import httpx
import pytest

from instagram_gateway.app import create_app
from instagram_gateway.config import Settings
from instagram_gateway.store import Store

from .fakes import FakeBrowser

TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def settings(tmp_path):
    return Settings(token=TOKEN, data_dir=tmp_path, pace="off")


@pytest.fixture
def browser():
    return FakeBrowser()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(settings):
    s = Store(settings.db_path)
    yield s
    s.close()


@pytest.fixture
def app(settings, browser, store, clock):
    return create_app(settings, browser, store, clock=clock)


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw", headers=AUTH) as c:
        yield c


@pytest.fixture
async def ready(client):
    """Sessão confirmada (primeiro /status)."""
    r = await client.get("/status")
    assert r.json()["session"] == "ok"
    return client
