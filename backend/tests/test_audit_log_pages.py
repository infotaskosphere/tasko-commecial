"""The activity log comes a page at a time; older screens still get a plain list."""
import asyncio

import pytest

import backend.server  # noqa: F401
from backend.models import User
from backend.server_modules.routes import dashboard_ops as ops


def test_one_page_with_the_total(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    db = mongomock_motor.AsyncMongoMockClient()["t"]
    monkeypatch.setattr(ops, "db", db)
    admin = User(id="a", email="a@example.test", role="admin", full_name="A", company_id="c")

    async def run():
        for n in range(120):
            await db.audit_logs.insert_one({"module": "task", "action": "UPDATE_TASK", "timestamp": f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}"})
        page = await ops.get_audit_logs(module="task", record_id=None, action=None, page=2, page_size=50, current_user=admin)
        assert page["total"] == 120 and len(page["items"]) == 50
        assert page["items"][0]["timestamp"].isoformat() == "2026-01-01T00:01:09"
        plain = await ops.get_audit_logs(module="task", record_id=None, action=None, page=None, page_size=50, current_user=admin)
        assert isinstance(plain, list) and len(plain) == 120

    asyncio.run(run())
