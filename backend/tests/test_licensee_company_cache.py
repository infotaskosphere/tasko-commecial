"""The licensee company allow-list is cached per user, not per licensee.

Regression: a manager's single-company list was served to the licensee admin (same customer, licence and
login company) within the 60-second cache window, so saving an invoice of another legal company failed with
"Cross-company access is not permitted".
"""
import asyncio
from types import SimpleNamespace

from backend import commercial_tenant_scope as scope
import backend.quotations as quotations

LOGIN = "cus-1"
OTHER = "co-ms-advisory"


def _user(uid, role):
    return SimpleNamespace(id=uid, role=role, email=f"{uid}@x.in", commercial_customer_id=LOGIN, license_id="lic-1")


def test_admin_and_manager_get_their_own_lists(monkeypatch):
    async def fake_visible(user, projection=None):
        # admins see every legal company of the licensee; managers only the login company
        return [{"id": LOGIN}, {"id": OTHER}] if user.role == "admin" else [{"id": LOGIN}]

    monkeypatch.setattr(quotations, "_tenant_visible_companies", fake_visible)
    scope._LICENSEE_COMPANY_CACHE.clear()
    manager, admin = _user("u-manager", "manager"), _user("u-admin", "admin")

    async def run():
        first = await scope._licensee_company_ids(manager, LOGIN)
        second = await scope._licensee_company_ids(admin, LOGIN)
        third = await scope._licensee_company_ids(manager, LOGIN)
        return first, second, third

    m1, a, m2 = asyncio.run(run())
    assert m1 == frozenset({LOGIN})
    assert a == frozenset({LOGIN, OTHER})
    assert m2 == frozenset({LOGIN})  # and the admin's wider list never reaches the manager


def test_failed_lookup_is_not_cached(monkeypatch):
    calls = {"n": 0}

    async def flaky(user, projection=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database hiccup")
        return [{"id": LOGIN}, {"id": OTHER}]

    monkeypatch.setattr(quotations, "_tenant_visible_companies", flaky)
    scope._LICENSEE_COMPANY_CACHE.clear()
    admin = _user("u-admin", "admin")

    async def run():
        return await scope._licensee_company_ids(admin, LOGIN), await scope._licensee_company_ids(admin, LOGIN)

    first, second = asyncio.run(run())
    assert first == frozenset({LOGIN})          # fail closed
    assert second == frozenset({LOGIN, OTHER})  # but recovers on the next request
