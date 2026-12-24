"""Staff under one company of a firm still see the tasks saved under another."""
from types import SimpleNamespace

import pytest

from backend import score_card, tenant_runtime
from backend.server_modules.routes import task_routes

FIRM = "cus-1"


@pytest.mark.asyncio
async def test_own_task_is_listed_and_opened_from_another_company(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    raw = mongomock_motor.AsyncMongoMockClient()["own"]
    await raw.companies.insert_many([{"id": FIRM, "commercial_customer_id": FIRM},
                                     {"id": "second", "commercial_customer_id": FIRM}])
    await raw.users.insert_one({"id": "me", "full_name": "Me", "company_id": "second"})
    await raw.tasks.insert_many([
        {"id": "mine", "title": "a", "company_id": FIRM, "assigned_to": "me"},
        {"id": "other", "title": "b", "company_id": FIRM, "assigned_to": "someone"},
        {"id": "stranger", "title": "c", "company_id": "cus-9", "assigned_to": "me"},
    ])
    scoped = SimpleNamespace(
        tasks=tenant_runtime.TenantAwareCollection(raw.tasks, "tasks"),
        users=raw.users, clients=raw.clients)
    monkeypatch.setattr(task_routes, "db", scoped)
    monkeypatch.setattr(score_card._dependencies, "_raw_db", raw, raising=False)
    monkeypatch.setattr(task_routes, "get_user_permissions", lambda user: {})
    me = SimpleNamespace(id="me", role="staff", company_id="second", commercial_customer_id=FIRM,
                         email="me@x", departments=[])
    token = tenant_runtime.set_authenticated_company("second")
    try:
        assert [t["id"] for t in await task_routes.get_tasks(me, page=None, page_size=None)] == ["mine"]
        assert (await task_routes.get_task_detail("mine", current_user=me))["id"] == "mine"
        # Universal Task Access: every task of the firm, never another firm's
        monkeypatch.setattr(task_routes, "get_user_permissions", lambda user: {"can_view_all_tasks": True})
        assert {t["id"] for t in await task_routes.get_tasks(me, page=None, page_size=None)} == {"mine", "other"}
    finally:
        tenant_runtime._current_company.reset(token)
