"""The console's System Health must report a reachable database and an importable AIWeave
engine as Healthy (it used to ping through the tenant facade, which is not a database)."""
import asyncio

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.server  # noqa: F401,E402
from backend import commercial_console_api as cc  # noqa: E402
from backend import dependencies as deps  # noqa: E402


class _PingClient:
    def __init__(self, ok=True):
        self.ok = ok
        self.admin = self

    async def command(self, name):
        if not self.ok:
            raise RuntimeError("No servers available")
        assert name == "ping"
        return {"ok": 1}


def _services(monkeypatch, client):
    raw = AsyncMongoMockClient()["health_t"]
    monkeypatch.setattr(deps, "client", client, raising=False)
    monkeypatch.setattr(deps, "_raw_db", raw, raising=False)
    asyncio.run(raw.aiweave_provider_accounts.insert_many([{"id": "a"}, {"id": "b"}]))
    result = asyncio.run(cc.get_system_health(None))
    return {s["name"]: s for s in result["services"]}


def test_reachable_database_and_aiweave_are_healthy(monkeypatch):
    services = _services(monkeypatch, _PingClient(ok=True))
    assert services["MongoDB Primary"]["status"] == "Healthy"
    assert services["AIWeave Omni Engine"]["status"] == "Healthy"
    assert "2 provisioned accounts" in services["AIWeave Omni Engine"]["message"]


def test_unreachable_database_is_degraded(monkeypatch):
    services = _services(monkeypatch, _PingClient(ok=False))
    assert services["MongoDB Primary"]["status"] == "Degraded"
    assert "No servers available" in services["MongoDB Primary"]["message"]
