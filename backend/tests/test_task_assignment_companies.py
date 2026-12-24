"""One licensee, several legal companies: colleagues can be given tasks, outsiders cannot."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend import server  # noqa: F401  loads the route modules
from backend.server_modules.routes import task_routes
from backend.tenant_runtime import reset_tenant_company_ids, set_tenant_company_ids


class _Collection:
    def __init__(self, rows):
        self.rows = rows

    async def find_one(self, query, projection=None):
        return next((r for r in self.rows if all(r.get(k) == v for k, v in query.items())), None)


def _run(monkeypatch, *, visible, everyone, companies=("co-a",), **refs):
    monkeypatch.setattr(task_routes, "db", SimpleNamespace(
        users=_Collection(visible),
        clients=_Collection([{"id": "cl-b", "company_id": "co-b"}]),
    ))
    monkeypatch.setattr(task_routes._dependencies, "_raw_db",
                        SimpleNamespace(users=_Collection(everyone)), raising=False)
    me = SimpleNamespace(id="me", company_id="co-a", commercial_customer_id="cus-1")

    async def go():
        token = set_tenant_company_ids(companies)
        try:
            await task_routes._assert_task_tenant_references(me, **refs)
        finally:
            reset_tenant_company_ids(token)

    asyncio.run(go())


COLLEAGUE = {"id": "u2", "company_id": "co-b", "commercial_customer_id": "cus-1"}
OUTSIDER = {"id": "u3", "company_id": "co-z", "commercial_customer_id": "cus-9"}


def test_colleague_in_another_company_of_the_same_account_is_allowed(monkeypatch):
    # Staff see only their own company through the scoped collection.
    _run(monkeypatch, visible=[], everyone=[COLLEAGUE], assigned_to="u2")
    _run(monkeypatch, visible=[], everyone=[COLLEAGUE], sub_assignees=["u2"])


def test_admin_can_use_any_of_the_licensee_companies(monkeypatch):
    _run(monkeypatch, visible=[COLLEAGUE], everyone=[], companies=("co-a", "co-b"),
         assigned_to="u2", client_id="cl-b")


def test_outsiders_are_still_refused(monkeypatch):
    with pytest.raises(HTTPException) as refused:
        _run(monkeypatch, visible=[], everyone=[OUTSIDER], assigned_to="u3")
    assert refused.value.status_code == 403
    with pytest.raises(HTTPException):
        _run(monkeypatch, visible=[], everyone=[], client_id="cl-b")
